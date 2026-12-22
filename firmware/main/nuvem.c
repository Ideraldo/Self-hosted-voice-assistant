#include "nuvem.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
#include "esp_crt_bundle.h"
#include "esp_http_client.h"
#include "esp_websocket_client.h"
#include "esp_timer.h"
#include "rosto.h"
#include "som.h"

static ajustes_t s_ajustes;
static nuvem_ao_evento_t s_ao_evento;
static esp_websocket_client_handle_t s_ws;
static bool s_aceito;
static char s_mensagem[4096];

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
    // Timer e alarme ainda nao existem neste firmware: o gateway nao os
    // oferece ao modelo enquanto isto for false.
    cJSON_AddBoolToObject(j, "local_tools", false);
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
        // Nao deveria chegar (ver `local_tools`). Responder evita que o turno
        // fique dez segundos esperando.
        cJSON *r = cJSON_CreateObject();
        cJSON_AddStringToObject(r, "type", "tool_result");
        cJSON_AddStringToObject(r, "id", cJSON_GetStringValue(cJSON_GetObjectItem(m, "id")) ?: "");
        cJSON_AddBoolToObject(r, "ok", false);
        cJSON_AddStringToObject(r, "error", "este aparelho ainda nao executa timer nem alarme");
        enviar_json(r);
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
        if (d->payload_offset + d->data_len >= (int)sizeof(s_mensagem)) break;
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
    esp_websocket_client_start(s_ws);
}

void nuvem_parar(void)
{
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

static esp_http_client_handle_t pedido(const char *caminho, const char *tipo, int timeout_ms)
{
    char url[160];
    snprintf(url, sizeof(url), "https://%s%s", s_ajustes.host, caminho);
    esp_http_client_config_t cfg = {
        .url = url,
        .method = HTTP_METHOD_POST,
        .crt_bundle_attach = esp_crt_bundle_attach,
        .timeout_ms = timeout_ms,
        .buffer_size = 4096,
    };
    esp_http_client_handle_t c = esp_http_client_init(&cfg);
    if (!c) return NULL;
    esp_http_client_set_header(c, "X-Device-Token", s_ajustes.token);
    esp_http_client_set_header(c, "Content-Type", tipo);
    return c;
}

static bool escrever(esp_http_client_handle_t c, const void *dados, int tamanho)
{
    const char *p = dados;
    while (tamanho > 0) {
        int n = esp_http_client_write(c, p, tamanho);
        if (n <= 0) return false;
        p += n;
        tamanho -= n;
    }
    return true;
}

static void u32(uint8_t *p, uint32_t v) { p[0] = v; p[1] = v >> 8; p[2] = v >> 16; p[3] = v >> 24; }
static void u16(uint8_t *p, uint16_t v) { p[0] = v; p[1] = v >> 8; }

char *nuvem_transcrever(const int16_t *pcm, size_t amostras)
{
    // WAV cru: 44 bytes de cabecalho e o PCM. Nao ha compressao na placa, e
    // 10 s de fala sao 320 KB, que o Wi-Fi leva em menos de um segundo.
    uint32_t bytes = amostras * sizeof(int16_t);
    uint8_t cab[44];
    memcpy(cab, "RIFF", 4); u32(cab + 4, 36 + bytes); memcpy(cab + 8, "WAVEfmt ", 8);
    u32(cab + 16, 16); u16(cab + 20, 1); u16(cab + 22, 1);
    u32(cab + 24, SOM_TAXA_DE_GRAVACAO); u32(cab + 28, SOM_TAXA_DE_GRAVACAO * 2);
    u16(cab + 32, 2); u16(cab + 34, 16); memcpy(cab + 36, "data", 4); u32(cab + 40, bytes);

    esp_http_client_handle_t c = pedido("/stt", "audio/wav", 30000);
    if (!c) return NULL;

    char *texto = NULL;
    char corpo[1024] = {0};
    int64_t inicio = esp_timer_get_time();
    esp_err_t aberto = esp_http_client_open(c, sizeof(cab) + bytes);
    if (aberto != ESP_OK) { rosto_depurar("/stt: %s", esp_err_to_name(aberto)); goto fim; }
    if (!escrever(c, cab, sizeof(cab)) || !escrever(c, pcm, bytes)) { rosto_depurar("/stt: envio cortado"); goto fim; }
    if (esp_http_client_fetch_headers(c) < 0) { rosto_depurar("/stt: sem resposta"); goto fim; }
    int status = esp_http_client_get_status_code(c);
    int total = 0, n;
    while (total < (int)sizeof(corpo) - 1
           && (n = esp_http_client_read(c, corpo + total, sizeof(corpo) - 1 - total)) > 0) {
        total += n;
    }
    rosto_depurar("/stt %d em %.1fs", status, (esp_timer_get_time() - inicio) / 1e6);
    if (status != 200) goto fim;
    cJSON *j = cJSON_Parse(corpo);
    const char *t = j ? cJSON_GetStringValue(cJSON_GetObjectItem(j, "text")) : NULL;
    if (t) texto = strdup(t);
    cJSON_Delete(j);

fim:
    esp_http_client_close(c);
    esp_http_client_cleanup(c);
    return texto;
}

static int procurar(const uint8_t *dados, int tamanho, const char *marca)
{
    for (int i = 0; i + 4 <= tamanho; i++) {
        if (memcmp(dados + i, marca, 4) == 0) return i;
    }
    return -1;
}

bool nuvem_falar(const char *texto, volatile bool *parar)
{
    cJSON *j = cJSON_CreateObject();
    cJSON_AddStringToObject(j, "text", texto);
    char *corpo = cJSON_PrintUnformatted(j);
    cJSON_Delete(j);
    if (!corpo) return false;

    esp_http_client_handle_t c = pedido("/tts", "application/json", 20000);
    uint8_t *buf = malloc(4096 + 4);
    bool ok = false, tocando = false;
    if (!c || !buf) goto fim;

    int tam = strlen(corpo);
    esp_err_t aberto = esp_http_client_open(c, tam);
    if (aberto != ESP_OK) { rosto_depurar("/tts: %s", esp_err_to_name(aberto)); goto fim; }
    if (!escrever(c, corpo, tam) || esp_http_client_fetch_headers(c) < 0) { rosto_depurar("/tts: sem resposta"); goto fim; }
    if (esp_http_client_get_status_code(c) != 200) {
        rosto_depurar("/tts %d", esp_http_client_get_status_code(c));
        goto fim;
    }

    // O WAV chega aos pedacos. Primeiro junta o cabecalho ate achar o bloco
    // "data"; dai em diante e PCM, tocado conforme chega.
    uint8_t cab[512];
    int no_cab = 0, recebido = 0, sobra = 0, quadro = 2, n;
    while (!*parar && (n = esp_http_client_read(c, (char *)buf + sobra, 4096)) > 0) {
        int bytes = n + sobra;
        if (!tocando) {
            int antes = recebido;
            recebido += n;
            int copia = n < (int)sizeof(cab) - no_cab ? n : (int)sizeof(cab) - no_cab;
            memcpy(cab + no_cab, buf, copia);
            no_cab += copia;
            int f = procurar(cab, no_cab, "fmt "), d = procurar(cab, no_cab, "data");
            if (f < 0 || d < 0 || d + 8 > no_cab || f + 24 > no_cab) {
                if (no_cab == (int)sizeof(cab)) goto fim;  // nao parece um WAV
                continue;
            }
            int canais = cab[f + 10] | cab[f + 11] << 8;
            int taxa = cab[f + 12] | cab[f + 13] << 8 | cab[f + 14] << 16 | cab[f + 15] << 24;
            int bits = cab[f + 22] | cab[f + 23] << 8;
            if (bits != 16 || canais < 1 || canais > 2 || !som_tocar_inicio(taxa, canais)) goto fim;
            tocando = true;
            rosto_depurar("voz: %d Hz, %d canal", taxa, canais);
            quadro = 2 * canais;
            // O PCM comeca logo depois do "data" e do tamanho dele.
            int inicio = d + 8 - antes;
            bytes = n - inicio;
            memmove(buf, buf + inicio, bytes);
        }
        // Um pedaco pode terminar no meio de uma amostra: o resto espera o proximo.
        sobra = bytes % quadro;
        som_tocar((const int16_t *)buf, (bytes - sobra) / 2);
        memmove(buf, buf + bytes - sobra, sobra);
    }
    ok = tocando;

fim:
    if (tocando) som_tocar_fim();
    else if (!*parar) rosto_depurar("nao toquei a resposta");
    if (c) { esp_http_client_close(c); esp_http_client_cleanup(c); }
    free(buf);
    free(corpo);
    return ok;
}
