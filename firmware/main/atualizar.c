#include "atualizar.h"
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include "assistente.h"
#include "esp_app_desc.h"
#include "esp_crt_bundle.h"
#include "esp_https_ota.h"
#include "esp_ota_ops.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "rosto.h"

// O CI publica aqui a cada mudanca na main (.github/workflows/firmware.yml).
#define ENDERECO "https://github.com/Ideraldo/Self-hosted-voice-assistant/releases/download/caixinha/ideraldinho-atualizacao.bin"
#define PRAZO_US (5 * 60 * 1000000LL)   // a versao nova tem isto para achar o gateway

static atomic_bool s_baixando;

static bool em_teste(void)
{
    esp_ota_img_states_t e;
    return esp_ota_get_state_partition(esp_ota_get_running_partition(), &e) == ESP_OK && e == ESP_OTA_IMG_PENDING_VERIFY;
}

// Um recado para depois do reinicio: 1 = troquei de versao.
static void recado(int v)
{
    nvs_handle_t h;
    if (nvs_open("atualizar", NVS_READWRITE, &h) != ESP_OK) return;
    nvs_set_i32(h, "recado", v);
    nvs_commit(h);
    nvs_close(h);
}

static int ler_recado(void)
{
    nvs_handle_t h;
    int32_t v = 0;
    if (nvs_open("atualizar", NVS_READONLY, &h) != ESP_OK) return 0;
    nvs_get_i32(h, "recado", &v);
    nvs_close(h);
    return v;
}

static bool e_a_mesma(const esp_app_desc_t *nova)
{
    const esp_app_desc_t *esta = esp_app_get_description();
    return strcmp(nova->version, esta->version) == 0 && strcmp(nova->project_name, esta->project_name) == 0
        && strcmp(nova->date, esta->date) == 0 && strcmp(nova->time, esta->time) == 0;
}

// Devolve o que dizer, ou NULL se vai reiniciar.
static const char *baixar(void)
{
    const esp_http_client_config_t http = {
        .url = ENDERECO,
        .crt_bundle_attach = esp_crt_bundle_attach,
        .timeout_ms = 15000,
        .buffer_size = 4096,
        .buffer_size_tx = 4096,   // o GitHub redireciona para um endereco de mais de 1 KB
        .keep_alive_enable = true,
    };
    const esp_https_ota_config_t cfg = {.http_config = &http};
    esp_https_ota_handle_t ota = NULL;
    esp_err_t e = esp_https_ota_begin(&cfg, &ota);
    if (e != ESP_OK) {
        rosto_depurar("atualizar: %s", esp_err_to_name(e));
        return "Não consegui baixar a atualização. Continuo na versão de antes.";
    }
    esp_app_desc_t nova;
    e = esp_https_ota_get_img_desc(ota, &nova);
    if (e == ESP_OK && e_a_mesma(&nova)) {
        esp_https_ota_abort(ota);
        return "Já estou na versão mais nova.";
    }
    if (e == ESP_OK && strcmp(nova.project_name, esp_app_get_description()->project_name) != 0) e = ESP_FAIL;
    int total = esp_https_ota_get_image_size(ota), antes = -1;
    while (e == ESP_OK && (e = esp_https_ota_perform(ota)) == ESP_ERR_HTTPS_OTA_IN_PROGRESS) {
        int pct = total > 0 ? (int)(100LL * esp_https_ota_get_image_len_read(ota) / total) : 0;
        if (pct / 5 != antes) {
            char t[64];
            snprintf(t, sizeof(t), "Atualizando: %d%%\n\nNao desligue", pct);
            rosto_por_cima(t);
            antes = pct / 5;
        }
        e = ESP_OK;
    }
    if (e != ESP_OK || !esp_https_ota_is_complete_data_received(ota)) {
        rosto_depurar("atualizar: parou, %s", esp_err_to_name(e));
        esp_https_ota_abort(ota);
        return "A atualização parou no meio. Continuo na versão de antes.";
    }
    if ((e = esp_https_ota_finish(ota)) != ESP_OK) {   // confere o arquivo inteiro antes de trocar
        rosto_depurar("atualizar: recusada, %s", esp_err_to_name(e));
        return "A atualização veio com defeito. Continuo na versão de antes.";
    }
    return NULL;
}

static void tarefa(void *arg)
{
    (void)arg;
    vTaskDelay(pdMS_TO_TICKS(3000));   // deixa a resposta ser falada
    const char *dizer = baixar();
    if (!dizer) {
        recado(1);
        rosto_por_cima("Pronto. Reiniciando");
        vTaskDelay(pdMS_TO_TICKS(1500));
        esp_restart();
    }
    rosto_por_cima(NULL);
    assistente_dizer(dizer);
    atomic_store(&s_baixando, false);
    vTaskDelete(NULL);
}

void atualizar_pedir(char *frase, size_t tam)
{
    if (!esp_ota_get_next_update_partition(NULL)) {
        strlcpy(frase, "Pra isso eu preciso ser instalado pelo cabo mais uma vez.", tam);
        return;
    }
    if (em_teste() || atomic_exchange(&s_baixando, true)) {
        strlcpy(frase, "Já estou cuidando disso.", tam);
        return;
    }
    if (xTaskCreate(tarefa, "atualizar", 8192, NULL, 3, NULL) != pdPASS) {
        atomic_store(&s_baixando, false);
        strlcpy(frase, "Estou sem memória pra atualizar agora.", tam);
        return;
    }
    strlcpy(frase, "Vou procurar uma versão nova. Se tiver, eu me atualizo e reinicio.", tam);
}

void atualizar_deu_certo(void)
{
    int r = ler_recado();
    bool nova = em_teste();
    if (nova) esp_ota_mark_app_valid_cancel_rollback();
    if (!r) return;
    recado(0);
    // Troquei e nao estou em teste: a nova caiu, e quem fala e a antiga.
    assistente_dizer(!nova ? "A versão nova não funcionou. Voltei pra anterior." : "Pronto, me atualizei.");
}

void atualizar_vigiar(void)
{
    static bool visto, testando;
    if (!visto) {
        visto = true;
        testando = em_teste();
    }
    if (!testando) return;
    if (!em_teste()) { testando = false; return; }
    if (esp_timer_get_time() > PRAZO_US) {
        rosto_depurar("a versao nova nao achou o gateway: voltando");
        esp_ota_mark_app_invalid_rollback_and_reboot();
    }
}
