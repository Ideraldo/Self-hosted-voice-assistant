#include "portal.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ajustes.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "rede.h"
#include "rosto.h"

static const char *TAG = "portal";
#define REDE_DO_PORTAL "Ideraldinho"

static const char PAGINA[] =
    "<!doctype html><html lang=pt-br><meta charset=utf-8>"
    "<meta name=viewport content='width=device-width,initial-scale=1'>"
    "<title>Ideraldinho</title>"
    "<style>body{font-family:system-ui;background:#05070c;color:#dbe7f3;margin:24px}"
    "label{display:block;margin:16px 0 4px}input{width:100%;padding:12px;font-size:16px;"
    "box-sizing:border-box;border-radius:8px;border:1px solid #38e0ff;background:#071018;color:#eafcff}"
    "button{margin-top:24px;width:100%;padding:14px;font-size:17px;border:0;border-radius:8px;"
    "background:#38e0ff;color:#04222b}</style>"
    "<h1>Ideraldinho</h1><form method=post action=/salvar>"
    "<label>Nome do Wi-Fi (2,4 GHz)</label><input name=ssid maxlength=32 required>"
    "<label>Senha do Wi-Fi</label><input name=senha type=password maxlength=64>"
    "<label>Endereco do gateway</label><input name=host maxlength=95 required "
    "value='ideraldinho.ideraldo.com'>"
    "<label>Token do aparelho</label><input name=token type=password maxlength=128 required>"
    "<button>Salvar e reiniciar</button></form></html>";

static const char SALVO[] =
    "<!doctype html><meta charset=utf-8><body style='font-family:system-ui;background:#05070c;"
    "color:#dbe7f3;margin:24px'><h1>Salvo</h1><p>A caixinha vai reiniciar e entrar no seu Wi-Fi.</p>";

// O corpo de um formulario vem como a=b&c=d, com + no lugar de espaco e %XX.
static void decodificar(char *s)
{
    char *o = s;
    for (; *s; s++) {
        if (*s == '+') {
            *o++ = ' ';
        } else if (*s == '%' && s[1] && s[2]) {
            char hex[3] = {s[1], s[2], 0};
            *o++ = (char)strtol(hex, NULL, 16);
            s += 2;
        } else {
            *o++ = *s;
        }
    }
    *o = '\0';
}

static void campo(const char *corpo, const char *nome, char *dest, size_t tam)
{
    // O valor codificado pode ter ate o triplo do tamanho final.
    size_t bruto_tam = tam * 3 + 1;
    char *bruto = calloc(1, bruto_tam);
    dest[0] = '\0';
    if (bruto && httpd_query_key_value(corpo, nome, bruto, bruto_tam) == ESP_OK) {
        decodificar(bruto);
        strlcpy(dest, bruto, tam);
    }
    free(bruto);
}

static esp_err_t ao_abrir(httpd_req_t *req)
{
    httpd_resp_set_type(req, "text/html");
    return httpd_resp_send(req, PAGINA, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t ao_salvar(httpd_req_t *req)
{
    char corpo[1024] = {0};
    int total = 0;
    while (total < req->content_len && total < (int)sizeof(corpo) - 1) {
        int n = httpd_req_recv(req, corpo + total, sizeof(corpo) - 1 - total);
        if (n <= 0) return ESP_FAIL;
        total += n;
    }

    ajustes_t a = {0};
    campo(corpo, "ssid", a.ssid, sizeof(a.ssid));
    campo(corpo, "senha", a.senha, sizeof(a.senha));
    campo(corpo, "host", a.host, sizeof(a.host));
    campo(corpo, "token", a.token, sizeof(a.token));
    // Ninguem le o corpo depois daqui, e ele tem senha dentro.
    memset(corpo, 0, sizeof(corpo));

    if (!a.ssid[0] || !a.host[0] || !a.token[0] || !ajustes_gravar(&a)) {
        httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "Faltou preencher algum campo.");
        return ESP_OK;
    }
    httpd_resp_set_type(req, "text/html");
    httpd_resp_send(req, SALVO, HTTPD_RESP_USE_STRLEN);
    ESP_LOGI(TAG, "ajustes gravados; reiniciando");
    vTaskDelay(pdMS_TO_TICKS(1500));
    esp_restart();
    return ESP_OK;
}

void portal_rodar(void)
{
    // Senha nova a cada vez, mostrada na tela: so quem esta olhando para a
    // caixinha entra na rede por onde a senha de casa vai passar.
    char senha[9];
    snprintf(senha, sizeof(senha), "%08u", (unsigned)(esp_random() % 100000000u));

    rede_ponto_de_acesso(REDE_DO_PORTAL, senha);
    rosto_aviso("Wi-Fi: " REDE_DO_PORTAL "\nSenha: %s\n\nDepois abra\n192.168.4.1", senha);

    httpd_handle_t servidor = NULL;
    httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
    ESP_ERROR_CHECK(httpd_start(&servidor, &cfg));
    httpd_uri_t abrir = {.uri = "/", .method = HTTP_GET, .handler = ao_abrir};
    httpd_uri_t salvar = {.uri = "/salvar", .method = HTTP_POST, .handler = ao_salvar};
    httpd_register_uri_handler(servidor, &abrir);
    httpd_register_uri_handler(servidor, &salvar);

    while (true) vTaskDelay(pdMS_TO_TICKS(1000));
}
