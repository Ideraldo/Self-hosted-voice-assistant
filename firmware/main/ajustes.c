#include "ajustes.h"
#include <string.h>
#include "nvs.h"
#include "nvs_flash.h"

#define ESPACO "ideraldinho"

void ajustes_iniciar(void)
{
    esp_err_t e = nvs_flash_init();
    if (e == ESP_ERR_NVS_NO_FREE_PAGES || e == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        nvs_flash_init();
    }
}

static bool ler(nvs_handle_t h, const char *chave, char *dest, size_t tam)
{
    size_t n = tam;
    return nvs_get_str(h, chave, dest, &n) == ESP_OK && dest[0] != '\0';
}

bool ajustes_ler(ajustes_t *a)
{
    memset(a, 0, sizeof(*a));
    nvs_handle_t h;
    if (nvs_open(ESPACO, NVS_READONLY, &h) != ESP_OK) return false;
    bool ok = ler(h, "ssid", a->ssid, sizeof(a->ssid));
    ler(h, "senha", a->senha, sizeof(a->senha));  // rede aberta: senha vazia
    ok = ler(h, "host", a->host, sizeof(a->host)) && ok;
    ok = ler(h, "token", a->token, sizeof(a->token)) && ok;
    nvs_close(h);
    return ok;
}

bool ajustes_gravar(const ajustes_t *a)
{
    nvs_handle_t h;
    if (nvs_open(ESPACO, NVS_READWRITE, &h) != ESP_OK) return false;
    bool ok = nvs_set_str(h, "ssid", a->ssid) == ESP_OK
           && nvs_set_str(h, "senha", a->senha) == ESP_OK
           && nvs_set_str(h, "host", a->host) == ESP_OK
           && nvs_set_str(h, "token", a->token) == ESP_OK
           && nvs_commit(h) == ESP_OK;
    nvs_close(h);
    return ok;
}

void ajustes_apagar(void)
{
    nvs_handle_t h;
    if (nvs_open(ESPACO, NVS_READWRITE, &h) != ESP_OK) return;
    nvs_erase_all(h);
    nvs_commit(h);
    nvs_close(h);
}

int ajustes_ler_volume(int padrao)
{
    nvs_handle_t h;
    int32_t v = padrao;
    if (nvs_open(ESPACO, NVS_READONLY, &h) == ESP_OK) {
        nvs_get_i32(h, "volume", &v);
        nvs_close(h);
    }
    return v;
}

void ajustes_gravar_volume(int volume)
{
    nvs_handle_t h;
    if (nvs_open(ESPACO, NVS_READWRITE, &h) != ESP_OK) return;
    nvs_set_i32(h, "volume", volume);
    nvs_commit(h);
    nvs_close(h);
}

bool ajustes_ler_por_nome(void)
{
    nvs_handle_t h;
    uint8_t v = 1;
    if (nvs_open(ESPACO, NVS_READONLY, &h) == ESP_OK) {
        nvs_get_u8(h, "por_nome", &v);
        nvs_close(h);
    }
    return v;
}

void ajustes_gravar_por_nome(bool por_nome)
{
    nvs_handle_t h;
    if (nvs_open(ESPACO, NVS_READWRITE, &h) != ESP_OK) return;
    nvs_set_u8(h, "por_nome", por_nome);
    nvs_commit(h);
    nvs_close(h);
}
