#include "som.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "bsp/esp-bsp.h"
#include "esp_codec_dev.h"
#include "esp_log.h"
#include "esp_timer.h"

static const char *TAG = "som";

// Volume e ganho de partida: os mesmos numeros do exemplo oficial da Waveshare
// para esta placa (bsp_extra), com o volume um pouco acima. Sao para ajustar
// com a placa na mesa.
#define VOLUME 75
#define GANHO_DO_MICROFONE 24.0f

// Quando parar de ouvir. Os tres numeros sao os do cliente web.
#define SILENCIO_MS 1600      // silencio depois da fala = terminou
#define SEM_FALA_MS 7000      // ninguem falou nada
#define BLOCO_MS 20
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
        ESP_LOGE(TAG, "nao abriu o audio a %d Hz", taxa);
        return false;
    }
    esp_codec_dev_set_out_vol(s_falante, VOLUME);
    esp_codec_dev_set_in_gain(s_microfone, GANHO_DO_MICROFONE);
    return true;
}

void som_iniciar(void)
{
    s_falante = bsp_audio_codec_speaker_init();
    s_microfone = bsp_audio_codec_microphone_init();
    assert(s_falante && s_microfone);
    abrir(SOM_TAXA_DE_GRAVACAO);
}

gravacao_t som_gravar(int16_t *pcm, size_t capacidade, size_t *amostras, volatile bool *parar)
{
    *amostras = 0;
    if (!abrir(SOM_TAXA_DE_GRAVACAO)) return GRAVACAO_FALHOU;

    const size_t por_bloco = SOM_TAXA_DE_GRAVACAO * BLOCO_MS / 1000;
    int16_t *bloco = malloc(por_bloco * 2 * sizeof(int16_t));
    if (!bloco) return GRAVACAO_FALHOU;

    // O piso de ruido se ajusta ao ambiente: num quarto com ventilador o
    // limiar fixo ou nunca dispara, ou nunca para.
    float piso = 200.0f;
    bool falou = false;
    int64_t inicio = esp_timer_get_time() / 1000, ultima_fala = inicio;
    gravacao_t resultado = GRAVACAO_SEM_FALA;

    while (*amostras + por_bloco <= capacidade && !*parar) {
        if (esp_codec_dev_read(s_microfone, bloco, por_bloco * 2 * sizeof(int16_t)) != ESP_CODEC_DEV_OK) {
            resultado = GRAVACAO_FALHOU;
            break;
        }
        int64_t agora = esp_timer_get_time() / 1000;
        if (agora - inicio < DESCARTE_MS) continue;

        // Dois microfones: a media dos dois e o mono que segue para o gateway.
        int64_t energia = 0;
        int16_t *destino = pcm + *amostras;
        for (size_t i = 0; i < por_bloco; i++) {
            int amostra = ((int)bloco[2 * i] + (int)bloco[2 * i + 1]) / 2;
            destino[i] = (int16_t)amostra;
            energia += (int64_t)amostra * amostra;
        }
        *amostras += por_bloco;

        float rms = sqrtf((float)(energia / (int64_t)por_bloco));
        float limiar = piso * 3.0f < 350.0f ? 350.0f : piso * 3.0f;
        if (rms > limiar) {
            falou = true;
            ultima_fala = agora;
        } else {
            piso = piso * 0.95f + rms * 0.05f;
        }

        if (falou && agora - ultima_fala > SILENCIO_MS) break;
        if (!falou && agora - inicio > SEM_FALA_MS) break;
    }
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
