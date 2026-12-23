#include "som.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "ajustes.h"
#include "bsp/esp-bsp.h"
#include "esp_codec_dev.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "fala.h"
#include "rosto.h"

// Volume e ganho de partida: os mesmos numeros do exemplo oficial da Waveshare
// para esta placa (bsp_extra), com o volume um pouco acima. Sao para ajustar
// com a placa na mesa.
#define VOLUME_DE_FABRICA 80
static volatile int s_volume = VOLUME_DE_FABRICA;
#define GANHO_DO_MICROFONE 24.0f

#define DESCARTE_MS 200       // o toque na tela faz barulho no microfone

static esp_codec_dev_handle_t s_falante, s_microfone;
static int s_canais_tocando;
static int s_taxa;            // a taxa em que os codecs estao abertos; 0 = fechados
static UBaseType_t s_prioridade;
#define PRIORIDADE_TOCANDO 7   // acima da tela (6): desenhar nao pode atrasar a voz

// Os dois codecs abrem juntos e na mesma taxa, em estereo: e a configuracao que
// o exemplo oficial usa, e os dois dividem o mesmo relogio.
static bool abrir(int taxa)
{
    // Entre duas frases a taxa e a mesma: reabrir so faria um estalo e uma pausa.
    if (taxa == s_taxa) return true;
    s_taxa = 0;
    esp_codec_dev_close(s_falante);
    esp_codec_dev_close(s_microfone);
    esp_codec_dev_sample_info_t fs = {.sample_rate = taxa, .channel = 2, .bits_per_sample = 16};
    if (esp_codec_dev_open(s_falante, &fs) != ESP_CODEC_DEV_OK
        || esp_codec_dev_open(s_microfone, &fs) != ESP_CODEC_DEV_OK) {
        rosto_depurar("audio nao abriu a %d Hz", taxa);
        return false;
    }
    esp_codec_dev_set_out_vol(s_falante, s_volume);
    esp_codec_dev_set_in_gain(s_microfone, GANHO_DO_MICROFONE);
    s_taxa = taxa;
    return true;
}

void som_iniciar(void)
{
    s_falante = bsp_audio_codec_speaker_init();
    s_microfone = bsp_audio_codec_microphone_init();
    assert(s_falante && s_microfone);
    s_volume = ajustes_ler_volume(VOLUME_DE_FABRICA);
    abrir(SOM_TAXA_DE_GRAVACAO);
}

void som_desligar(void)
{
    if (!s_falante) return;
    s_taxa = 0;
    esp_codec_dev_close(s_falante);
    esp_codec_dev_close(s_microfone);
}

#define POR_BLOCO (SOM_TAXA_DE_GRAVACAO * FALA_BLOCO_MS / 1000)

bool som_escutar(void)
{
    return abrir(SOM_TAXA_DE_GRAVACAO);
}

bool som_bloco(int16_t *mono, float *nivel)
{
    static int16_t bloco[POR_BLOCO * 2];
    int e = esp_codec_dev_read(s_microfone, bloco, sizeof(bloco));
    if (e != ESP_CODEC_DEV_OK) {
        rosto_depurar("microfone: erro %d", e);
        s_taxa = 0;  // a proxima vez reabre os codecs do zero
        return false;
    }
    // Dois microfones: a media dos dois e o mono que segue para o gateway.
    int64_t soma = 0, energia = 0;
    for (size_t i = 0; i < POR_BLOCO; i++) {
        int amostra = ((int)bloco[2 * i] + (int)bloco[2 * i + 1]) / 2;
        mono[i] = (int16_t)amostra;
        soma += amostra;
        energia += (int64_t)amostra * amostra;
    }
    // Sem a media: um microfone com desvio constante pareceria barulho.
    float media = (float)soma / POR_BLOCO;
    float variancia = (float)energia / POR_BLOCO - media * media;
    *nivel = sqrtf(variancia > 0 ? variancia : 0);
    return true;
}

gravacao_t som_gravar(int16_t *pcm, size_t capacidade, size_t *amostras, volatile bool *parar,
                      const fala_estado_t *fundo)
{
    if (!fundo) *amostras = 0;
    if (!som_escutar()) return GRAVACAO_FALHOU;

    static fala_estado_t fala;
    fala_iniciar(&fala);
    if (fundo) {
        // So o barulho do quarto: o nome ja dito nao conta como pedido.
        memcpy(fala.janela, fundo->janela, sizeof(fala.janela));
        fala.n = fundo->n;
        fala.pos = fundo->pos;
        fala.nivel = fundo->nivel;
    }
    int64_t inicio = esp_timer_get_time() / 1000;
    int blocos = 0;
    fala_t veredito = FALA_SEGUE;
    gravacao_t resultado = GRAVACAO_SEM_FALA;

    while (*amostras + POR_BLOCO <= capacidade && !*parar && veredito == FALA_SEGUE) {
        float nivel;
        if (!som_bloco(pcm + *amostras, &nivel)) {
            resultado = GRAVACAO_FALHOU;
            break;
        }
        if (!fundo && esp_timer_get_time() / 1000 - inicio < DESCARTE_MS) continue;
        *amostras += POR_BLOCO;
        veredito = fala_bloco(&fala, nivel);
        // O rabo do proprio nome ainda esta no ar: nao e o pedido.
        if (fundo && blocos < 300 / FALA_BLOCO_MS) { fala.falou = false; fala.seguidos = 0; fala.silencio_ms = 0; }
        // Barras do rosto: 100 e cerca de quatro vezes o limite de fala.
        float acima = fala.limiar > 0 ? (fala.nivel - fala.limiar * 0.6f) / (fala.limiar * 3.4f) : 0;
        rosto_nivel((int)(100 * sqrtf(acima > 0 ? acima : 0)));
        if (++blocos % 10 == 0) {
            rosto_depurar_vivo("mic %d (fala > %d)%s", (int)fala.nivel, (int)fala.limiar,
                               fala.falou ? " ouvindo" : "");
        }
    }
    bool falou = fala.falou;
    rosto_depurar("gravei %.1fs pico %d ruido %d%s", *amostras / (float)SOM_TAXA_DE_GRAVACAO,
                  (int)fala.pico, (int)fala.piso,
                  *parar ? " (toque)" : veredito == FALA_NINGUEM ? " (nada)" : "");

    // O segundo toque manda o que ja foi dito, mesmo sem o detector ter certeza.
    if (resultado != GRAVACAO_FALHOU && (falou || (*parar && *amostras > SOM_TAXA_DE_GRAVACAO / 2))) {
        resultado = GRAVACAO_COM_FALA;
    }
    return resultado;
}

bool som_tocar_inicio(int taxa, int canais)
{
    s_canais_tocando = canais;
    if (!abrir(taxa)) return false;
    s_prioridade = uxTaskPriorityGet(NULL);
    vTaskPrioritySet(NULL, PRIORIDADE_TOCANDO);
    return true;
}

void som_tocar(const int16_t *pcm, size_t amostras)
{
    // A boca abre com a voz de verdade, e nao num ciclo fixo.
    float soma = 0;
    for (size_t i = 0; i < amostras; i++) soma += (float)pcm[i] * pcm[i];
    if (amostras) rosto_nivel((int)(100 * sqrtf(sqrtf(soma / amostras) / 7000.0f)));

    if (s_canais_tocando == 2) {
        esp_codec_dev_write(s_falante, (void *)pcm, amostras * sizeof(int16_t));
        return;
    }
    // Mono vira estereo repetindo a amostra, em blocos pequenos na pilha.
    int16_t par[512];
    while (amostras > 0) {
        size_t n = amostras > 256 ? 256 : amostras;
        for (size_t i = 0; i < n; i++) par[2 * i] = par[2 * i + 1] = pcm[i];
        esp_codec_dev_write(s_falante, par, n * 2 * sizeof(int16_t));
        pcm += n;
        amostras -= n;
    }
}

void som_tocar_fim(void)
{
    // Um pouco de silencio empurra o fim da frase para fora do buffer do I2S.
    int16_t silencio[512] = {0};
    for (int i = 0; i < 6; i++) esp_codec_dev_write(s_falante, silencio, sizeof(silencio));
    rosto_nivel(0);
    vTaskPrioritySet(NULL, s_prioridade);
}

void som_bipe(void)
{
    // Duas notas curtas ao conectar: provam o alto-falante sem depender da rede.
    if (!som_tocar_inicio(SOM_TAXA_DE_GRAVACAO, 1)) return;
    static int16_t nota[SOM_TAXA_DE_GRAVACAO / 8];
    const int n = sizeof(nota) / sizeof(nota[0]);
    const float hz[2] = {660.0f, 880.0f};
    for (int k = 0; k < 2; k++) {
        for (int i = 0; i < n; i++) {
            float volume = 6000.0f * (1.0f - (float)i / n);
            nota[i] = (int16_t)(volume * sinf(6.2831853f * hz[k] * i / SOM_TAXA_DE_GRAVACAO));
        }
        som_tocar(nota, n);
    }
    som_tocar_fim();
}

#define VOLUME_DO_ALARME 75

static void nota(float hz, int ms, float volume)
{
    static int16_t pcm[SOM_TAXA_DE_GRAVACAO / 50];
    const int por = sizeof(pcm) / sizeof(pcm[0]), total = SOM_TAXA_DE_GRAVACAO / 1000 * ms;
    for (int i = 0; i < total; i += por) {
        for (int k = 0; k < por; k++) {
            float t = (float)(i + k) / SOM_TAXA_DE_GRAVACAO, cai = 1.0f - (float)(i + k) / total;
            // A oitava por cima atravessa um quarto melhor que o tom puro.
            pcm[k] = (int16_t)(volume * cai * (0.7f * sinf(6.2831853f * hz * t) + 0.3f * sinf(12.566371f * hz * t)));
        }
        som_tocar(pcm, por);
    }
}

void som_alarme(float forca, volatile bool *parar)
{
    static const float MELODIA[] = {784, 988, 1175, 988, 1175, 1568};
    if (!som_tocar_inicio(SOM_TAXA_DE_GRAVACAO, 1)) return;
    if (s_volume < VOLUME_DO_ALARME) esp_codec_dev_set_out_vol(s_falante, VOLUME_DO_ALARME);
    for (size_t i = 0; i < sizeof(MELODIA) / sizeof(MELODIA[0]) && !*parar; i++) nota(MELODIA[i], 240, 4000 + 14000 * forca);
    som_tocar_fim();
    esp_codec_dev_set_out_vol(s_falante, s_volume);
}

void som_aviso(void)
{
    if (!som_tocar_inicio(SOM_TAXA_DE_GRAVACAO, 1)) return;
    if (s_volume < VOLUME_DO_ALARME) esp_codec_dev_set_out_vol(s_falante, VOLUME_DO_ALARME);
    nota(880, 200, 10000);
    nota(1319, 450, 10000);
    som_tocar_fim();
    esp_codec_dev_set_out_vol(s_falante, s_volume);
}

int som_volume_mudar(int passo)
{
    int v = s_volume + passo;
    s_volume = v < 10 ? 10 : v > 100 ? 100 : v;
    esp_codec_dev_set_out_vol(s_falante, s_volume);  // vale ja, no meio de uma fala
    ajustes_gravar_volume(s_volume);
    return s_volume;
}
