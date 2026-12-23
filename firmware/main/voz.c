#include "voz.h"
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include "adpcm.h"
#include "esp_err.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/idf_additions.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nuvem.h"
#include "rosto.h"
#include "som.h"
#include "wav.h"

#define ADIANTADAS 3             // frases na PSRAM ao mesmo tempo
#define NA_FILA 24
#define FOLGA_MS 400             // so comeca a tocar com pelo menos isto guardado
#define FOLGA_SEM_SABER_MS 1500  // quando nao da para prever a chegada do resto
#define SEM_TAMANHO (1536 * 1024)  // se o servidor nao disser o tamanho: ~35 s
#define ESPERA_MAXIMA_MS 15000

struct voz {
    atomic_int donos;            // quem baixa e quem toca; o ultimo libera
    char *texto;
    uint8_t *dados;
    int capacidade;
    atomic_int recebido, total;
    int64_t comecou;             // quando chegou o primeiro pedaco
    int primeiro;
    atomic_bool fim, cancelada;
    bool tem_vaga;
    SemaphoreHandle_t chegou;
};

static QueueHandle_t s_fila;
static SemaphoreHandle_t s_vagas;
static int16_t *s_pcm;

static void largar(voz_t *v)
{
    if (atomic_fetch_sub(&v->donos, 1) != 1) return;
    heap_caps_free(v->dados);
    if (v->tem_vaga) xSemaphoreGive(s_vagas);
    vSemaphoreDelete(v->chegou);
    free(v->texto);
    free(v);
}

static bool guardar(void *contexto, const void *dados, int n, int total)
{
    voz_t *v = contexto;
    if (atomic_load(&v->cancelada)) return false;
    if (!v->dados) {
        v->comecou = esp_timer_get_time();
        v->primeiro = n;
        atomic_store(&v->total, total);
        v->capacidade = total > 0 ? total : SEM_TAMANHO;
        v->dados = heap_caps_malloc(v->capacidade, MALLOC_CAP_SPIRAM);
        if (!v->dados) { rosto_depurar("voz: sem memoria para %d KB", v->capacidade / 1024); return false; }
    }
    int ja = atomic_load(&v->recebido);
    if (ja + n > v->capacidade) return false;
    memcpy(v->dados + ja, dados, n);
    atomic_store(&v->recebido, ja + n);  // depois do memcpy: quem toca le ate aqui
    xSemaphoreGive(v->chegou);
    return true;
}

static void baixar(void *arg)
{
    (void)arg;
    for (;;) {
        voz_t *v;
        xQueueReceive(s_fila, &v, portMAX_DELAY);
        if (!v) { nuvem_aquecer(); continue; }
        xSemaphoreTake(s_vagas, portMAX_DELAY);
        v->tem_vaga = true;
        if (!atomic_load(&v->cancelada)) nuvem_baixar_voz(v->texto, guardar, v);
        atomic_store(&v->fim, true);
        xSemaphoreGive(v->chegou);
        largar(v);
    }
}

void voz_iniciar(void)
{
    s_fila = xQueueCreate(NA_FILA, sizeof(voz_t *));
    s_vagas = xSemaphoreCreateCounting(ADIANTADAS, ADIANTADAS);
    s_pcm = heap_caps_malloc(ADPCM_AMOSTRAS(ADPCM_BLOCO_MAX) * sizeof(int16_t), MALLOC_CAP_SPIRAM);
    assert(s_fila && s_vagas && s_pcm);
    // A pilha fica na PSRAM: esta tarefa so espera a rede. Quem grava na flash nao pode.
    // Sem esta tarefa ele ficaria mudo para sempre: melhor reiniciar.
    ESP_ERROR_CHECK(xTaskCreateWithCaps(baixar, "voz", 8192, NULL, 4, NULL, MALLOC_CAP_SPIRAM) == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
}

void voz_aquecer(void)
{
    voz_t *nada = NULL;
    xQueueSend(s_fila, &nada, 0);
}

voz_t *voz_pedir(const char *texto)
{
    voz_t *v = calloc(1, sizeof(*v));
    if (!v) return NULL;
    v->texto = strdup(texto);
    v->chegou = xSemaphoreCreateBinary();
    atomic_init(&v->donos, 2);
    if (!v->texto || !v->chegou || xQueueSend(s_fila, &v, 0) != pdTRUE) {
        if (v->chegou) vSemaphoreDelete(v->chegou);
        free(v->texto);
        free(v);
        return NULL;
    }
    return v;
}

void voz_soltar(voz_t *v)
{
    if (!v) return;
    atomic_store(&v->cancelada, true);
    largar(v);
}

// Espera ter `alvo` bytes, ou o fim. Devolve quantos ha.
static int esperar(voz_t *v, int alvo, volatile bool *parar)
{
    int64_t limite = esp_timer_get_time() + ESPERA_MAXIMA_MS * 1000LL;
    while (!*parar && !atomic_load(&v->fim) && atomic_load(&v->recebido) < alvo
           && esp_timer_get_time() < limite) {
        xSemaphoreTake(v->chegou, pdMS_TO_TICKS(100));
    }
    return atomic_load(&v->recebido);
}

// Da para tocar o resto sem parar no meio? Compara o ritmo da chegada com o da
// fala: com Wi-Fi bom comeca na hora, com Wi-Fi ruim espera juntar mais.
static bool da_para_tocar(voz_t *v, int pos, int por_segundo, int folga_ms)
{
    int ha = atomic_load(&v->recebido), total = atomic_load(&v->total);
    if (atomic_load(&v->fim) || (total > 0 && ha >= total)) return true;
    int guardado_ms = (int64_t)(ha - pos) * 1000 / por_segundo;
    if (guardado_ms < folga_ms) return false;
    int64_t ms = (esp_timer_get_time() - v->comecou) / 1000;
    if (total <= 0 || ms < 1 || ha <= v->primeiro) return guardado_ms >= FOLGA_SEM_SABER_MS;
    int64_t falta_ms = (int64_t)(total - ha) * ms / (ha - v->primeiro);
    return falta_ms * 3 / 2 < (int64_t)(total - pos) * 1000 / por_segundo;
}

static bool juntar(voz_t *v, int pos, int por_segundo, int folga_ms, volatile bool *parar)
{
    int64_t limite = esp_timer_get_time() + ESPERA_MAXIMA_MS * 1000LL;
    while (!*parar && !da_para_tocar(v, pos, por_segundo, folga_ms)) {
        if (esp_timer_get_time() > limite) return false;
        xSemaphoreTake(v->chegou, pdMS_TO_TICKS(50));
    }
    return true;
}

bool voz_tocar(voz_t *v, volatile bool *parar)
{
    if (!v) return false;
    wav_t w = {0};
    int ha = 0;
    for (int alvo = 44; !w.dados; alvo = ha + 1) {
        ha = esperar(v, alvo, parar);
        if (v->dados && wav_ler(v->dados, ha, &w)) break;
        if (ha < alvo || ha > 4096) {
            if (!*parar) rosto_depurar("nao toquei a resposta");
            return false;
        }
    }

    const int quadro = w.bloco ? w.bloco : 2 * w.canais;
    const int bloco = w.bloco ? w.bloco : w.taxa / 50 * quadro;   // PCM: 20 ms
    const int por_segundo = w.bloco ? (int64_t)w.taxa * w.bloco / ADPCM_AMOSTRAS(w.bloco) : w.taxa * quadro;
    int pos = w.dados, faltas = 0, folga = FOLGA_MS;
    juntar(v, pos, por_segundo, folga, parar);
    if (!som_tocar_inicio(w.taxa, w.canais)) return false;
    nuvem_primeiro_som();

    while (!*parar) {
        // `fim` antes de `recebido`: na ordem inversa o ultimo pedaco se perderia.
        bool fim = atomic_load(&v->fim);
        ha = atomic_load(&v->recebido);
        int n = ha - pos < bloco ? ha - pos : bloco;
        if (n < bloco && !fim) {
            // Faltou: uma pausa maior incomoda menos que varias pequenas seguidas.
            faltas++;
            rosto_nivel(0);
            folga = folga * 2 > 3000 ? 3000 : folga * 2;
            if (!juntar(v, pos, por_segundo, folga, parar)) break;  // parou de chegar
            continue;
        }
        if (w.bloco) {
            int16_t *pcm = s_pcm;   // so uma voz toca por vez
            int k = adpcm_abrir(v->dados + pos, n, pcm);
            // Em pedacos de 20 ms: a boca acompanha.
            for (int i = 0; i < k; i += w.taxa / 50) som_tocar(pcm + i, k - i < w.taxa / 50 ? k - i : w.taxa / 50);
        } else {
            n = n / quadro * quadro;
            som_tocar((const int16_t *)(v->dados + pos), n / 2);
        }
        if (n <= 0) break;
        pos += n;
    }
    som_tocar_fim();
    bool cortada = !*parar && atomic_load(&v->total) > atomic_load(&v->recebido);
    nuvem_anotar_voz(faltas, cortada);
    rosto_depurar("voz %.1fs, %d falhas%s, ram %uk", (pos - w.dados) / (float)por_segundo, faltas,
                  cortada ? ", CORTADA" : "",
                  (unsigned)(heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA) / 1024));
    return true;
}
