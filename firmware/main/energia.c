#include "energia.h"
#include <stdint.h>
#include "bsp/esp-bsp.h"
#include "driver/i2c_master.h"
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "rosto.h"

static const char *TAG = "energia";

#define ENDERECO 0x34
#define ESPERA_MS 100
#define R_ESTADO1 0x00      // bit 5: cabo ligado; bit 3: bateria presente
#define R_ESTADO2 0x01      // bits 6-5: 01 carregando
#define R_CHIP 0x03         // 0x4A no AXP2101
#define R_COMUM 0x10        // bit 0: desligar tudo
#define R_SEGURAR 0x22      // bit 1: segurar o PWR age; bit 0: 1 reinicia, 0 desliga
#define R_TEMPOS 0x27       // bits 3-2: quanto segurar; 00 = 4 s
#define R_MEDIDAS 0x30      // bit 1: termistor da bateria; bit 0: tensao
#define R_PORCENTO 0xA4

#define TELA_PARADA_S 10    // sem um quadro novo por isto: a tela travou, reinicia
#define MARCA 0x7e1a7a4a

static i2c_master_dev_handle_t s_chip;
static RTC_NOINIT_ATTR uint32_t s_marca;  // sobrevive ao reinicio, nao ao desligar

static bool ler(uint8_t reg, uint8_t *valor)
{
    return i2c_master_transmit_receive(s_chip, &reg, 1, valor, 1, ESPERA_MS) == ESP_OK;
}

static bool mudar(uint8_t reg, uint8_t apagar, uint8_t acender)
{
    uint8_t v;
    if (!ler(reg, &v)) return false;
    uint8_t par[2] = {reg, (uint8_t)((v & ~apagar) | acender)};
    return i2c_master_transmit(s_chip, par, 2, ESPERA_MS) == ESP_OK;
}

static void ler_bateria(void)
{
    uint8_t e1, e2, pct;
    if (!s_chip || !ler(R_ESTADO1, &e1) || !ler(R_ESTADO2, &e2) || !ler(R_PORCENTO, &pct)) return;
    bool tem = e1 & (1 << 3);
    rosto_bateria(tem && pct <= 100 ? pct : -1, ((e2 >> 5) & 3) == 1, e1 & (1 << 5));
}

static void vigiar(void *arg)
{
    (void)arg;
    uint32_t visto = rosto_quadros();
    int parada = 0;
    for (int s = 0;; s++) {
        if (s % 5 == 0) ler_bateria();
        vTaskDelay(pdMS_TO_TICKS(1000));

        uint32_t agora = rosto_quadros();
        parada = agora == visto ? parada + 1 : 0;
        visto = agora;
        if (parada >= TELA_PARADA_S) {
            ESP_LOGE(TAG, "tela parada ha %d s; reiniciando", parada);
            s_marca = MARCA;
            esp_restart();
        }
    }
}

static const char *por_que_ligou(void)
{
    if (s_marca == MARCA) return "a tela tinha travado";
    switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "ligado";
    case ESP_RST_SW: return "reinicio pedido";
    case ESP_RST_PANIC: return "o programa quebrou";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT: return "o programa travou";
    case ESP_RST_BROWNOUT: return "faltou energia";
    default: return "outro motivo";
    }
}

void energia_iniciar(void)
{
    rosto_depurar("liguei: %s", por_que_ligou());
    s_marca = 0;

    const i2c_device_config_t cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = ENDERECO,
        .scl_speed_hz = 400000,
    };
    uint8_t chip = 0;
    if (i2c_master_bus_add_device(bsp_i2c_get_handle(), &cfg, &s_chip) != ESP_OK
        || !ler(R_CHIP, &chip) || chip != 0x4A) {
        rosto_depurar("chip de energia nao respondeu");
        s_chip = NULL;
    } else {
        bool ok = mudar(R_TEMPOS, 0x0C, 0)   // segurar por 4 s
               && mudar(R_SEGURAR, 0, 0x03)  // e o chip reinicia a placa
               && mudar(R_MEDIDAS, 0x02, 0x01);  // sem termistor nesta placa
        if (!ok) rosto_depurar("botao do meio nao configurado");
    }
    if (xTaskCreate(vigiar, "energia", 4096, NULL, 3, NULL) != pdPASS) rosto_depurar("sem memoria: ninguem vigia a tela");
}

bool energia_desligar(void)
{
    return s_chip && mudar(R_COMUM, 0, 0x01);
}
