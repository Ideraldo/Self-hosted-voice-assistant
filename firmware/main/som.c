#include "som.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "ajustes.h"
#include "bsp/esp-bsp.h"
#include "esp_codec_dev.h"
#include "esp_log.h"
#include "esp_timer.h"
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

// Os dois codecs abrem juntos e na mesma taxa, em estereo: e a configuracao que
// o exemplo oficial usa, e os dois dividem o mesmo relogio.
static bool abrir(int taxa)
{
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

gravacao_t som_gravar(int16_t *pcm, size_t capacidade, size_t *amostras, volatile bool *parar)
{
    *amostras = 0;
    if (!abrir(SOM_TAXA_DE_GRAVACAO)) return GRAVACAO_FALHOU;

    const size_t por_bloco = SOM_TAXA_DE_GRAVACAO * FALA_BLOCO_MS / 1000;
    int16_t *bloco = malloc(por_bloco * 2 * sizeof(int16_t));
    if (!bloco) return GRAVACAO_FALHOU;

    static fala_estado_t fala;
    fala_iniciar(&fala);
    int64_t inicio = esp_timer_get_time() / 1000;
    int blocos = 0;
    fala_t veredito = FALA_SEGUE;
    gravacao_t resultado = GRAVACAO_SEM_FALA;

    while (*amostras + por_bloco <= capacidade && !*parar && veredito == FALA_SEGUE) {
        int e = esp_codec_dev_read(s_microfone, bloco, por_bloco * 2 * sizeof(int16_t));
        if (e != ESP_CODEC_DEV_OK) {
            rosto_depurar("microfone: erro %d", e);
            resultado = GRAVACAO_FALHOU;
            break;
        }
        if (esp_timer_get_time() / 1000 - inicio < DESCARTE_MS) continue;

        // Dois microfones: a media dos dois e o mono que segue para o gateway.
        int16_t *destino = pcm + *amostras;
        int64_t soma = 0, energia = 0;
        for (size_t i = 0; i < por_bloco; i++) {
            int amostra = ((int)bloco[2 * i] + (int)bloco[2 * i + 1]) / 2;
            destino[i] = (int16_t)amostra;
            soma += amostra;
            energia += (int64_t)amostra * amostra;
        }
        *amostras += por_bloco;

        // Sem a media: um microfone com desvio constante pareceria barulho.
        float media = (float)soma / por_bloco;
        float variancia = (float)energia / por_bloco - media * media;
        veredito = fala_bloco(&fala, sqrtf(variancia > 0 ? variancia : 0));
        if (++blocos % 10 == 0) {
            rosto_depurar_vivo("mic %d (fala > %d)%s", (int)fala.nivel, (int)fala.limiar,
                               fala.falou ? " ouvindo" : "");
        }
    }
    bool falou = fala.falou;
    rosto_depurar("gravei %.1fs pico %d ruido %d%s", *amostras / (float)SOM_TAXA_DE_GRAVACAO,
                  (int)fala.pico, (int)fala.piso,
                  *parar ? " (toque)" : veredito == FALA_NINGUEM ? " (nada)" : "");
    free(bloco);

    // O segundo toque manda o que ja foi dito, mesmo sem o detector ter certeza.
    if (resultado != GRAVACAO_FALHOU && (falou || (*parar && *amostras > SOM_TAXA_DE_GRAVACAO / 2))) {
        resultado = GRAVACAO_COM_FALA;
    }
    return resultado;
}

bool som_tocar_inicio(int taxa, int canais)
{
    s_canais_tocando = canais;
    return abrir(taxa);
}

void som_tocar(const int16_t *pcm, size_t amostras)
{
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

int som_volume_mudar(int passo)
{
    int v = s_volume + passo;
    s_volume = v < 10 ? 10 : v > 100 ? 100 : v;
    esp_codec_dev_set_out_vol(s_falante, s_volume);  // vale ja, no meio de uma fala
    ajustes_gravar_volume(s_volume);
    return s_volume;
}
