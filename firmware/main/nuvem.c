#include "nuvem.h"
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "adpcm.h"
#include "cJSON.h"
#include "esp_crt_bundle.h"
#include "esp_heap_caps.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_websocket_client.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "rosto.h"
#include "som.h"
#include "tarefas.h"

static ajustes_t s_ajustes;
static nuvem_ao_evento_t s_ao_evento;
static esp_websocket_client_handle_t s_ws;
static bool s_aceito;
#define MENSAGEM_MAX 4096
static char *s_mensagem;          // na PSRAM: a RAM interna e curta
static SemaphoreHandle_t s_vez;   // um pedido HTTP por vez

// ---------- a conversa: /ws ----------

static void avisar(nuvem_tipo_t tipo)
{
    nuvem_evento_t e = {.tipo = tipo};
    s_ao_evento(&e);
}

static void enviar_json(cJSON *json)
{
    char *texto = cJSON_PrintUnformatted(json);
    if (texto) {
        esp_websocket_client_send_text(s_ws, texto, strlen(texto), pdMS_TO_TICKS(5000));
        free(texto);
    }
    cJSON_Delete(json);
}

static void apresentar(void)
{
    cJSON *j = cJSON_CreateObject();
    cJSON_AddStringToObject(j, "type", "session_start");
    cJSON_AddStringToObject(j, "device_id", "caixinha");
    cJSON_AddStringToObject(j, "token", s_ajustes.token);
    // Timer, alarme e lembrete moram aqui (tarefas.c): o gateway pode oferecer.
    cJSON_AddBoolToObject(j, "local_tools", true);
    enviar_json(j);
}

static void receber(const char *texto)
{
    cJSON *m = cJSON_Parse(texto);
    if (!m) return;
    const char *tipo = cJSON_GetStringValue(cJSON_GetObjectItem(m, "type"));
    if (!tipo) { cJSON_Delete(m); return; }

    if (strcmp(tipo, "state") == 0) {
        // O primeiro `state` e a resposta ao session_start: o token foi aceito.
        if (!s_aceito) { s_aceito = true; avisar(NUVEM_CONECTOU); }
        const char *valor = cJSON_GetStringValue(cJSON_GetObjectItem(m, "value"));
        nuvem_evento_t e = {
            .tipo = NUVEM_ESTADO,
            .parado = valor && strcmp(valor, "idle") == 0,
            .espera_resposta = cJSON_IsTrue(cJSON_GetObjectItem(m, "expects_reply")),
        };
        s_ao_evento(&e);
    } else if (strcmp(tipo, "transcript") == 0) {
        // As parciais do assistente sao as frases conforme saem do modelo; a
        // final e a soma delas, ja dita.
        const char *papel = cJSON_GetStringValue(cJSON_GetObjectItem(m, "role"));
        const char *fala = cJSON_GetStringValue(cJSON_GetObjectItem(m, "text"));
        bool final = !cJSON_IsFalse(cJSON_GetObjectItem(m, "final"));
        if (papel && fala && strcmp(papel, "assistant") == 0 && !final) {
            nuvem_evento_t e = {.tipo = NUVEM_FALA, .texto = strdup(fala)};
            if (e.texto) s_ao_evento(&e);
        }
    } else if (strcmp(tipo, "tool_call") == 0) {
        enum { FRASE_MAX = 700 };
        char *frase = heap_caps_calloc(1, FRASE_MAX, MALLOC_CAP_SPIRAM);
        const char *nome = cJSON_GetStringValue(cJSON_GetObjectItem(m, "name"));
        bool pergunta = false;
        bool ok = nome && frase && tarefas_executar(nome, cJSON_GetObjectItem(m, "args"), frase, FRASE_MAX, &pergunta);
        rosto_depurar("%s: %s", nome ? nome : "?", ok ? frase : "nao conheco");
        cJSON *r = cJSON_CreateObject();
        cJSON_AddStringToObject(r, "type", "tool_result");
        cJSON_AddStringToObject(r, "id", cJSON_GetStringValue(cJSON_GetObjectItem(m, "id")) ?: "");
        cJSON_AddBoolToObject(r, "ok", ok);
        cJSON_AddStringToObject(r, ok ? "value" : "error", ok ? frase : "este aparelho nao sabe fazer isso");
        if (pergunta) cJSON_AddBoolToObject(r, "expects_reply", true);
        enviar_json(r);
        heap_caps_free(frase);
    } else if (strcmp(tipo, "error") == 0) {
        // Erro antes do primeiro `state`: o session_start foi recusado.
        avisar(s_aceito ? NUVEM_ERRO : NUVEM_RECUSOU);
    }
    cJSON_Delete(m);
}

static void ao_ws(void *arg, esp_event_base_t base, int32_t id, void *dados)
{
    esp_websocket_event_data_t *d = dados;
    switch (id) {
    case WEBSOCKET_EVENT_CONNECTED:
        s_aceito = false;
        apresentar();
        break;
    case WEBSOCKET_EVENT_DISCONNECTED:
    case WEBSOCKET_EVENT_CLOSED:
        s_aceito = false;
        avisar(NUVEM_CAIU);
        break;
    case WEBSOCKET_EVENT_DATA:
        // 0x1 = texto, 0x0 = continuacao. Uma mensagem pode vir em pedacos.
        if (d->op_code != 0x1 && d->op_code != 0x0) break;
        if (d->payload_offset + d->data_len >= MENSAGEM_MAX) break;
        memcpy(s_mensagem + d->payload_offset, d->data_ptr, d->data_len);
        if (d->payload_offset + d->data_len >= d->payload_len) {
            s_mensagem[d->payload_len] = '\0';
            receber(s_mensagem);
        }
        break;
    default:
        break;
    }
}

void nuvem_iniciar(const ajustes_t *ajustes, nuvem_ao_evento_t ao_evento)
{
    s_ajustes = *ajustes;
    s_ao_evento = ao_evento;
    s_vez = xSemaphoreCreateMutex();
    s_mensagem = heap_caps_malloc(MENSAGEM_MAX, MALLOC_CAP_SPIRAM);
    assert(s_vez && s_mensagem);

    static char uri[160];
    snprintf(uri, sizeof(uri), "wss://%s/ws", s_ajustes.host);
    esp_websocket_client_config_t cfg = {
        .uri = uri,
        .crt_bundle_attach = esp_crt_bundle_attach,
        .reconnect_timeout_ms = 3000,
        // Reiniciar o gateway fecha o fio com aperto de mao, e por padrao a
        // biblioteca trata isso como despedida: a cada atualizacao do servidor
        // a caixinha ficava cinza ate alguem tirar da tomada (22/12/2026).
        .enable_close_reconnect = true,
        .network_timeout_ms = 10000,
        // O fio morre calado atras de NAT e proxy; o ping descobre em segundos.
        .ping_interval_sec = 15,
        .pingpong_timeout_sec = 20,
        .buffer_size = 2048,
        .task_stack = 6144,
    };
    s_ws = esp_websocket_client_init(&cfg);
    esp_websocket_register_events(s_ws, WEBSOCKET_EVENT_ANY, ao_ws, NULL);
    esp_err_t e = s_ws ? esp_websocket_client_start(s_ws) : ESP_ERR_NO_MEM;
    ESP_LOGI("memoria", "interna livre %u, maior pedaco %u; conversa: %s",
             (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT),
             (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT), esp_err_to_name(e));
    if (e != ESP_OK) {
        // Calado, ele ficava em "Procurando o gateway" para sempre (22/12/2026).
        rosto_aviso("Faltou memoria para conectar\n\nReiniciando em 20 s");
        vTaskDelay(pdMS_TO_TICKS(20000));
        esp_restart();
    }
}

void nuvem_parar(void)
{
    if (!s_ws) return;
    esp_websocket_client_stop(s_ws);
}

bool nuvem_enviar_frase(const char *texto)
{
    if (!s_aceito) return false;
    cJSON *j = cJSON_CreateObject();
    cJSON_AddStringToObject(j, "type", "utterance");
    cJSON_AddStringToObject(j, "text", texto);
    enviar_json(j);
    return true;
}

// ---------- pedidos HTTP: /stt e /tts ----------

// Uma conexao so, que fica aberta entre um pedido e outro. Abrir uma por frase
// custava um aperto de mao de TLS por frase (medido em 22/12/2026: dois a cinco
// segundos entre a resposta pronta e a voz pedida).
static esp_http_client_handle_t s_http;
static int64_t s_ultimo_uso;
static atomic_int s_falhas, s_cortadas, s_refeitos;
// A espera que a pessoa sente: do fim da fala ao primeiro som. So existe aqui; o
// servidor ve os pedacos dela. Vai no pedido seguinte, uma vez.
static int64_t s_fim_da_fala;   // so a tarefa do assistente mexe
static atomic_int s_espera_ms;
static atomic_int s_bateria = -1, s_sono_min, s_sono_pct;

#define PARADA_MS 3000          // sem nenhum byte por isto: refaz o pedido
#define TENTATIVAS 4

void nuvem_anotar_voz(int falhas, bool cortada)
{
    atomic_fetch_add(&s_falhas, falhas);
    if (cortada) atomic_fetch_add(&s_cortadas, 1);
}

void nuvem_anotar_bateria(int pct) { atomic_store(&s_bateria, pct); }

void nuvem_anotar_sono(int minutos, int gastou)
{
    atomic_store(&s_sono_pct, gastou);
    atomic_store(&s_sono_min, minutos);
}

void nuvem_fim_da_fala(int64_t quando)
{
    s_fim_da_fala = quando;
}

void nuvem_primeiro_som(void)
{
    if (!s_fim_da_fala) return;   // segunda frase, ou um lembrete
    int ms = (int)((esp_timer_get_time() - s_fim_da_fala) / 1000);
    s_fim_da_fala = 0;
    atomic_store(&s_espera_ms, ms);
    rosto_depurar("respondi em %.1fs", ms / 1000.0);
}

static void desligar(void)
{
    if (!s_http) return;
    esp_http_client_close(s_http);
    // O corpo que chegou junto do cabecalho e nao foi lido sairia na proxima resposta.
    esp_http_client_clear_response_buffer(s_http);
}

static bool escrever(const void *dados, size_t tamanho)
{
    const char *p = dados;
    while (tamanho > 0) {
        int n = esp_http_client_write(s_http, p, tamanho > 8192 ? 8192 : tamanho);
        if (n <= 0) return false;
        p += n;
        tamanho -= n;
    }
    return true;
}

// Manda o pedido e espera o cabecalho. Devolve o tamanho do corpo, 0 se o
// servidor nao disser, ou -1. Quem chama tem a vez, e le o corpo ate o fim.
static int pedir(const char *caminho, const char *tipo, const void *corpo, size_t tamanho,
                 int espera_ms, int *status)
{
    char url[160], estado[128];
    snprintf(url, sizeof(url), "https://%s%s", s_ajustes.host, caminho);
    if (!s_http) {
        esp_http_client_config_t cfg = {
            .url = url,
            .crt_bundle_attach = esp_crt_bundle_attach,
            .buffer_size = 4096,
            .keep_alive_enable = true,
        };
        s_http = esp_http_client_init(&cfg);
        if (!s_http) return -1;
        esp_http_client_set_header(s_http, "X-Device-Token", s_ajustes.token);
    }
    int sinal = 0;
    esp_wifi_sta_get_rssi(&sinal);
    snprintf(estado, sizeof(estado), "wifi=%ddBm ram=%uk falhas=%d cortadas=%d refeitos=%d", sinal,
             (unsigned)(heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_DMA) / 1024),
             atomic_load(&s_falhas), atomic_load(&s_cortadas), atomic_load(&s_refeitos));
    // O /health nao anota: qualquer um pode chama-lo.
    int espera = tamanho ? atomic_exchange(&s_espera_ms, 0) : 0;
    if (espera > 0) snprintf(estado + strlen(estado), sizeof(estado) - strlen(estado), " espera=%d", espera);
    int bateria = atomic_load(&s_bateria), sono = tamanho ? atomic_exchange(&s_sono_min, 0) : 0;
    if (bateria >= 0) snprintf(estado + strlen(estado), sizeof(estado) - strlen(estado), " bat=%d", bateria);
    if (sono > 0) snprintf(estado + strlen(estado), sizeof(estado) - strlen(estado), " sono=%d:%d", sono, atomic_load(&s_sono_pct));
    esp_http_client_set_url(s_http, url);
    esp_http_client_set_method(s_http, tamanho ? HTTP_METHOD_POST : HTTP_METHOD_GET);
    esp_http_client_set_header(s_http, "X-Caixinha", estado);
    if (tamanho) esp_http_client_set_header(s_http, "Content-Type", tipo);
    esp_http_client_set_timeout_ms(s_http, espera_ms);

    // A conexao guardada pode ter morrido calada: a segunda vez abre outra.
    for (int vez = 0; vez < 2; vez++) {
        esp_err_t e = esp_http_client_open(s_http, tamanho);
        int64_t total = e == ESP_OK && escrever(corpo, tamanho) ? esp_http_client_fetch_headers(s_http) : -1;
        if (total >= 0) {
            s_ultimo_uso = esp_timer_get_time();
            *status = esp_http_client_get_status_code(s_http);
            return (int)total;
        }
        desligar();
        atomic_fetch_add(&s_refeitos, 1);
        if (vez) rosto_depurar("%s: %s", caminho, e == ESP_OK ? "sem resposta" : esp_err_to_name(e));
    }
    return -1;
}

static int ler(char *destino, int cabe)
{
    int total = 0, n;
    while (total < cabe && (n = esp_http_client_read(s_http, destino + total, cabe - total)) > 0) total += n;
    // Sobrou corpo no fio: a proxima resposta sairia misturada com ele.
    if (!esp_http_client_is_complete_data_received(s_http)) desligar();
    return total;
}

void nuvem_aquecer(void)
{
    if (s_ultimo_uso && esp_timer_get_time() - s_ultimo_uso < 20 * 1000000LL) return;
    xSemaphoreTake(s_vez, portMAX_DELAY);
    char resto[768];
    int status;
    if (pedir("/health", NULL, NULL, 0, 5000, &status) >= 0) ler(resto, sizeof(resto));
    xSemaphoreGive(s_vez);
}

char *nuvem_transcrever(const int16_t *pcm, size_t amostras)
{
    int64_t inicio = esp_timer_get_time();
    // Comprimido: 10 s de fala sao 80 KB em vez de 320.
    uint8_t *wav = heap_caps_malloc(adpcm_tamanho(amostras), MALLOC_CAP_SPIRAM);
    if (!wav) { rosto_depurar("/stt: sem memoria"); return NULL; }
    size_t bytes = adpcm_wav(pcm, amostras, SOM_TAXA_DE_GRAVACAO, wav);

    char *texto = NULL, corpo[1024] = {0};
    int status = 0;
    xSemaphoreTake(s_vez, portMAX_DELAY);
    if (pedir("/stt", "audio/wav", wav, bytes, 20000, &status) >= 0) ler(corpo, sizeof(corpo) - 1);
    xSemaphoreGive(s_vez);
    heap_caps_free(wav);

    rosto_depurar("/stt %d em %.1fs", status, (esp_timer_get_time() - inicio) / 1e6);
    if (status != 200) return NULL;
    cJSON *j = cJSON_Parse(corpo);
    const char *t = j ? cJSON_GetStringValue(cJSON_GetObjectItem(j, "text")) : NULL;
    if (t) texto = strdup(t);
    cJSON_Delete(j);
    return texto;
}

void nuvem_baixar_voz(const char *texto, nuvem_receber_t receber, void *contexto)
{
    cJSON *j = cJSON_CreateObject();
    cJSON_AddStringToObject(j, "text", texto);
    cJSON_AddStringToObject(j, "formato", "adpcm");
    char *corpo = cJSON_PrintUnformatted(j);
    cJSON_Delete(j);
    char *buf = malloc(4096);
    if (!corpo || !buf) goto fim;

    xSemaphoreTake(s_vez, portMAX_DELAY);
    int ja = 0;                 // quanto quem toca ja recebeu
    for (int vez = 0; vez < TENTATIVAS; vez++) {
        int status = 0;
        int total = pedir("/tts", "application/json", corpo, strlen(corpo), 12000, &status);
        if (total < 0) continue;
        if (status != 200) { rosto_depurar("/tts %d", status); desligar(); break; }

        // O gateway guarda a frase pronta: pedir de novo e barato, e o que ja
        // chegou e pulado.
        esp_http_client_set_timeout_ms(s_http, PARADA_MS);
        int lido = 0, n;
        bool quer = true;
        while (quer && (n = esp_http_client_read(s_http, buf, 4096)) > 0) {
            int pular = ja > lido ? (ja - lido < n ? ja - lido : n) : 0;
            lido += n;
            if (n > pular) {
                quer = receber(contexto, buf + pular, n - pular, total);
                ja = lido;
            }
        }
        if (!quer) { desligar(); break; }
        if (esp_http_client_is_complete_data_received(s_http)) break;
        desligar();
        atomic_fetch_add(&s_refeitos, 1);
        rosto_depurar("/tts: parou em %d de %d, refazendo", lido, total);
    }
    xSemaphoreGive(s_vez);

fim:
    free(buf);
    free(corpo);
}
