#include "voz.h"
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include "esp_err.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nuvem.h"
#include "rosto.h"
#include "som.h"
#include "wav.h"

#define ADIANTADAS 3             // frases na PSRAM ao mesmo tempo
#define NA_FILA 24
#define FOLGA_MS 400             // so comeca a tocar com isto guardado
#define SEM_TAMANHO (1536 * 1024)  // se o servidor nao disser o tamanho: ~35 s
#define ESPERA_MAXIMA_MS 30000

struct voz {
    atomic_int donos;            // quem baixa e quem toca; o ultimo libera
    char *texto;
    uint8_t *dados;
    int capacidade;
    atomic_int recebido;
    atomic_bool fim, cancelada;
    bool tem_vaga;
    SemaphoreHandle_t chegou;
};

static QueueHandle_t s_fila;
static SemaphoreHandle_t s_vagas;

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
    assert(s_fila && s_vagas);
    // Sem esta tarefa ele ficaria mudo para sempre: melhor reiniciar.
    ESP_ERROR_CHECK(xTaskCreate(baixar, "voz", 8192, NULL, 4, NULL) == pdPASS ? ESP_OK : ESP_ERR_NO_MEM);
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

    const int quadro = 2 * w.canais;
    const int bloco = w.taxa / 50 * quadro;                  // 20 ms
    const int folga = w.taxa / 1000 * FOLGA_MS * quadro;
    int pos = w.dados, faltas = 0;
    esperar(v, pos + folga, parar);
    if (!som_tocar_inicio(w.taxa, w.canais)) return false;

    while (!*parar) {
        // `fim` antes de `recebido`: na ordem inversa o ultimo pedaco se perderia.
        bool fim = atomic_load(&v->fim);
        ha = atomic_load(&v->recebido);
        int n = ha - pos < bloco ? (ha - pos) / quadro * quadro : bloco;
        if (n < bloco && !fim) {
            faltas++;
            rosto_nivel(0);
            if (esperar(v, pos + folga, parar) == ha && !atomic_load(&v->fim)) break;  // parou de chegar
            continue;
        }
        if (n == 0) break;
        som_tocar((const int16_t *)(v->dados + pos), n / 2);
        pos += n;
    }
    som_tocar_fim();
    rosto_depurar("voz %.1fs, %d falhas, ram %uk", (pos - w.dados) / (float)(w.taxa * quadro), faltas,
                  (unsigned)(heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA) / 1024));
    return true;
}
