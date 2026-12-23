#include "energia.h"
#include <stdint.h>
#include <time.h>
#include "assistente.h"
#include "bsp/esp-bsp.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "driver/rtc_io.h"
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_sleep.h"
#include "esp_system.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nuvem.h"
#include "rede.h"
#include "rosto.h"
#include "som.h"
#include "sono.h"
#include "tarefas.h"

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

// Sobrevivem ao sono, e zeram em qualquer outro reinicio.
static RTC_DATA_ATTR int64_t s_despertar, s_dormiu_em;
static RTC_DATA_ATTR int s_pct_ao_dormir;

static bool s_dormia, s_quieto, s_noite;
static volatile bool s_pode_dormir;
static bool s_cabo = true;      // ate o chip dizer o contrario, nao dorme
static int s_pct = -1;

#define ACORDA_TOQUE BSP_LCD_TOUCH_INT   // baixo = encostaram na tela
#define ACORDA_MAIS GPIO_NUM_18          // baixo = apertado
#define ACORDA_MEIO GPIO_NUM_16          // alto = apertado
static const gpio_num_t ACORDAM[] = {ACORDA_TOQUE, ACORDA_MAIS, ACORDA_MEIO};
// Soltos, estes pinos reiniciariam o toque e a tela ou ligariam o amplificador.
static const gpio_num_t SEGUROS[] = {BSP_LCD_TOUCH_RST, BSP_LCD_RST, BSP_POWER_AMP_IO};
#define QUANTOS(v) (sizeof(v) / sizeof((v)[0]))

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
    s_cabo = e1 & (1 << 5);
    s_pct = tem && pct <= 100 ? pct : -1;
    rosto_bateria(s_pct, ((e2 >> 5) & 3) == 1, s_cabo);
    nuvem_anotar_bateria(s_pct);
}

static void ver_a_hora(void)
{
    time_t agora = time(NULL);
    struct tm t;
    localtime_r(&agora, &t);
    s_noite = t.tm_year > 100 && sono_noite(t.tm_hour);   // sem relogio certo, e dia
    rosto_noite(s_noite);
}

static void vigiar(void *arg)
{
    (void)arg;
    uint32_t visto = rosto_quadros();
    int parada = 0;
    for (int s = 0;; s++) {
        if (s % 5 == 0) { ler_bateria(); ver_a_hora(); }
        rede_economizar(!s_cabo && rosto_dormindo());
        if (s % 5 == 0 && energia_quer_dormir() && !assistente_dormir()) energia_dormir();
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
    case ESP_RST_DEEPSLEEP: return "acordei";
    case ESP_RST_SW: return "reinicio pedido";
    case ESP_RST_PANIC: return "o programa quebrou";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT: return "o programa travou";
    case ESP_RST_BROWNOUT: return "faltou energia";
    default: return "outro motivo";
    }
}

// ---------- o sono ----------

static bool abrir_chip(void)
{
    if (s_chip) return true;
    const i2c_device_config_t cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = ENDERECO,
        .scl_speed_hz = 400000,
    };
    uint8_t chip = 0;
    if (i2c_master_bus_add_device(bsp_i2c_get_handle(), &cfg, &s_chip) == ESP_OK
        && ler(R_CHIP, &chip) && chip == 0x4A) return true;
    s_chip = NULL;
    return false;
}

static void apagar(void)
{
    for (size_t i = 0; i < QUANTOS(ACORDAM); i++) {
        rtc_gpio_init(ACORDAM[i]);
        rtc_gpio_set_direction(ACORDAM[i], RTC_GPIO_MODE_INPUT_ONLY);
        rtc_gpio_pulldown_dis(ACORDAM[i]);
        if (ACORDAM[i] == ACORDA_MEIO) rtc_gpio_pullup_dis(ACORDAM[i]);
        else rtc_gpio_pullup_en(ACORDAM[i]);
    }
    vTaskDelay(pdMS_TO_TICKS(20));
    // Um pino que ja esta no nivel de acordar acordaria na hora, a noite inteira:
    // fica de fora, e os outros continuam valendo.
    uint64_t baixos = 0;
    if (rtc_gpio_get_level(ACORDA_TOQUE)) baixos |= BIT64(ACORDA_TOQUE);
    if (rtc_gpio_get_level(ACORDA_MAIS)) baixos |= BIT64(ACORDA_MAIS);
    esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH, ESP_PD_OPTION_ON);   // mantem os pull-ups
    if (baixos) esp_sleep_enable_ext1_wakeup(baixos, ESP_EXT1_WAKEUP_ANY_LOW);
    if (!rtc_gpio_get_level(ACORDA_MEIO)) esp_sleep_enable_ext0_wakeup(ACORDA_MEIO, 1);
    esp_sleep_enable_timer_wakeup(sono_cochilo(time(NULL), s_despertar) * 1000000ULL);
    esp_deep_sleep_start();
}

void energia_espiar(void)
{
    if (esp_reset_reason() != ESP_RST_DEEPSLEEP) return;
    s_dormia = true;
    if (esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_TIMER) {
        uint8_t e1 = 0;
        bool cabo = abrir_chip() && ler(R_ESTADO1, &e1) && (e1 & (1 << 5));
        bool hora = s_despertar && time(NULL) >= s_despertar;
        if (!cabo && !hora) apagar();
        s_quieto = !cabo;
    }
    for (size_t i = 0; i < QUANTOS(ACORDAM); i++) {
        rtc_gpio_hold_dis(ACORDAM[i]);
        rtc_gpio_deinit(ACORDAM[i]);
    }
    gpio_deep_sleep_hold_dis();
    for (size_t i = 0; i < QUANTOS(SEGUROS); i++) gpio_hold_dis(SEGUROS[i]);
}

bool energia_dormia(void) { return s_dormia; }
bool energia_quieto(void) { return s_quieto && !rosto_mexido(); }
void energia_pode_dormir(void) { s_pode_dormir = true; }

bool energia_quer_dormir(void)
{
    return s_pode_dormir && s_chip && !rosto_em_debug()
        && sono_hora(s_cabo, s_noite, energia_quieto(), rosto_parado_s())
        && sono_cabe(time(NULL), tarefas_proximo());
}

void energia_dormir(void)
{
    int64_t agora = time(NULL), proximo = tarefas_proximo();
    if (!sono_cabe(agora, proximo)) return;
    s_despertar = sono_despertar(agora, proximo);
    // Religar para acertar o relogio nao interrompe a conta da noite.
    if (!s_dormiu_em) { s_dormiu_em = agora; s_pct_ao_dormir = s_pct; }
    ESP_LOGI(TAG, "dormindo");
    rosto_apagar();
    som_desligar();
    esp_wifi_stop();
    gpio_set_level(BSP_POWER_AMP_IO, 0);
    for (size_t i = 0; i < QUANTOS(SEGUROS); i++) gpio_hold_en(SEGUROS[i]);
    gpio_deep_sleep_hold_en();
    apagar();
}

// Quanto a noite custou, para o log do gateway: e o que diz se dormir compensa.
static void contar_a_noite(void)
{
    if (!s_dormiu_em || s_quieto) return;
    int minutos = (int)((time(NULL) - s_dormiu_em) / 60), gastou = s_pct_ao_dormir - s_pct;
    s_dormiu_em = 0;
    if (s_pct < 0 || s_pct_ao_dormir < 0 || s_cabo || minutos < 1) return;
    rosto_depurar("dormi %dh%02d e gastei %d%%", minutos / 60, minutos % 60, gastou);
    nuvem_anotar_sono(minutos, gastou > 0 ? gastou : 0);
}

void energia_iniciar(void)
{
    rosto_depurar("liguei: %s", por_que_ligou());
    s_marca = 0;

    if (!abrir_chip()) {
        rosto_depurar("chip de energia nao respondeu");
    } else {
        bool ok = mudar(R_TEMPOS, 0x0C, 0)   // segurar por 4 s
               && mudar(R_SEGURAR, 0, 0x03)  // e o chip reinicia a placa
               && mudar(R_MEDIDAS, 0x02, 0x01);  // sem termistor nesta placa
        if (!ok) rosto_depurar("botao do meio nao configurado");
        ler_bateria();
        contar_a_noite();
    }
    if (xTaskCreate(vigiar, "energia", 4096, NULL, 3, NULL) != pdPASS) rosto_depurar("sem memoria: ninguem vigia a tela");
}

bool energia_desligar(void)
{
    return s_chip && mudar(R_COMUM, 0, 0x01);
}
