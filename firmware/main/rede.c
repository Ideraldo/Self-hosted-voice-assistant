#include "rede.h"
#include <string.h>
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"

static const char *TAG = "rede";
static EventGroupHandle_t s_eventos;
#define COM_IP BIT0

static void ao_evento(void *arg, esp_event_base_t base, int32_t id, void *dados)
{
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        // Roteador reiniciou, sinal caiu: insiste para sempre. Um aparelho de
        // mesa que desiste do Wi-Fi so volta com alguem tirando da tomada.
        xEventGroupClearBits(s_eventos, COM_IP);
        ESP_LOGW(TAG, "wifi caiu; reconectando");
        esp_wifi_connect();
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        ESP_LOGI(TAG, "wifi no ar");
        xEventGroupSetBits(s_eventos, COM_IP);
    }
}

void rede_iniciar(void)
{
    s_eventos = xEventGroupCreate();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID, ao_evento, NULL, NULL);
    esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP, ao_evento, NULL, NULL);
}

void rede_conectar(const char *ssid, const char *senha)
{
    esp_netif_create_default_wifi_sta();
    wifi_config_t wc = {0};
    strlcpy((char *)wc.sta.ssid, ssid, sizeof(wc.sta.ssid));
    strlcpy((char *)wc.sta.password, senha, sizeof(wc.sta.password));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wc));
    ESP_ERROR_CHECK(esp_wifi_start());
    // Sem economia enquanto conversa: ela custa centenas de ms em cada pedido.
    esp_wifi_set_ps(WIFI_PS_NONE);
}

void rede_economizar(bool sim)
{
    static bool economizando;
    if (sim == economizando) return;
    if (esp_wifi_set_ps(sim ? WIFI_PS_MIN_MODEM : WIFI_PS_NONE) == ESP_OK) economizando = sim;
}

bool rede_esperar(int ms)
{
    return xEventGroupWaitBits(s_eventos, COM_IP, pdFALSE, pdTRUE, pdMS_TO_TICKS(ms)) & COM_IP;
}

bool rede_no_ar(void)
{
    return xEventGroupGetBits(s_eventos) & COM_IP;
}

void rede_ponto_de_acesso(const char *nome, const char *senha)
{
    esp_netif_create_default_wifi_ap();
    wifi_config_t wc = {0};
    strlcpy((char *)wc.ap.ssid, nome, sizeof(wc.ap.ssid));
    wc.ap.ssid_len = strlen(nome);
    wc.ap.max_connection = 2;
    // Com senha: a senha do Wi-Fi de casa e o token passam por esta rede.
    strlcpy((char *)wc.ap.password, senha, sizeof(wc.ap.password));
    wc.ap.authmode = WIFI_AUTH_WPA2_PSK;
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &wc));
    ESP_ERROR_CHECK(esp_wifi_start());
}
