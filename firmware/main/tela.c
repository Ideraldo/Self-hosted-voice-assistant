#include "tela.h"
#include <assert.h>
#include "bsp/esp-bsp.h"   // primeiro: display.h e touch.h usam tipos que ele traz
#include "bsp/display.h"
#include "bsp/touch.h"
#include "esp_lcd_panel_io.h"
#include "esp_lv_adapter.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

// Por que nao bsp_display_start(): ela desenha em buffers na PSRAM, e o driver
// SPI entao pede, a CADA faixa enviada, uma copia de ate 48 KB contiguos na RAM
// interna. Com TLS e Wi-Fi disputando a mesma RAM o pedido falha, a faixa nao
// chega ao painel e ficam restos do quadro anterior (foto de 22/12/2026). Aqui
// os dois buffers sao internos e reservados uma vez, ao ligar.
#define LINHAS_POR_FAIXA 20

static esp_lcd_panel_io_handle_t s_io;

// O CO5300 so aceita janelas que comecam em par e terminam em impar.
static void arredondar(lv_event_t *e)
{
    lv_area_t *a = lv_event_get_param(e);
    a->x1 &= ~1;
    a->y1 &= ~1;
    a->x2 |= 1;
    a->y2 |= 1;
}

void tela_iniciar(void)
{
    const esp_lv_adapter_config_t adaptador = ESP_LV_ADAPTER_DEFAULT_CONFIG();
    ESP_ERROR_CHECK(esp_lv_adapter_init(&adaptador));

    esp_lcd_panel_handle_t painel;
    esp_lcd_panel_io_handle_t io;
    const bsp_display_config_t barramento = {
        .max_transfer_sz = BSP_LCD_H_RES * LINHAS_POR_FAIXA * BSP_LCD_BITS_PER_PIXEL / 8,
    };
    ESP_ERROR_CHECK(bsp_display_new(&barramento, &painel, &io));
    s_io = io;

    const esp_lv_adapter_display_config_t cfg = {
        .panel = painel,
        .panel_io = io,
        .profile = {
            .interface = ESP_LV_ADAPTER_PANEL_IF_OTHER,
            .rotation = ESP_LV_ADAPTER_ROTATE_0,
            .hor_res = BSP_LCD_H_RES,
            .ver_res = BSP_LCD_V_RES,
            .buffer_height = LINHAS_POR_FAIXA,
            .use_psram = false,
            .require_double_buffer = true,
        },
        .tear_avoid_mode = ESP_LV_ADAPTER_TEAR_AVOID_MODE_NONE,
    };
    lv_display_t *tela = esp_lv_adapter_register_display(&cfg);
    assert(tela);
    lv_display_add_event_cb(tela, arredondar, LV_EVENT_INVALIDATE_AREA, NULL);

    const bsp_display_cfg_t orientacao = {.touch_flags = {.swap_xy = 1, .mirror_y = 1}};
    esp_lcd_touch_handle_t toque;
    ESP_ERROR_CHECK(bsp_touch_new(&orientacao, &toque));
    const esp_lv_adapter_touch_config_t cfg_toque = ESP_LV_ADAPTER_TOUCH_DEFAULT_CONFIG(tela, toque);
    lv_indev_t *dedo = esp_lv_adapter_register_touch(&cfg_toque);
    assert(dedo);

    ESP_ERROR_CHECK(esp_lv_adapter_start());
}

// Nao use bsp_display_lock(0): o cabecalho do BSP promete que 0 espera para
// sempre, mas o adaptador le 0 como "nao espere". A trava falhava calada e duas
// tarefas mexiam no LVGL ao mesmo tempo, que e como a tela congelava.
void tela_travar(void) { ESP_ERROR_CHECK(esp_lv_adapter_lock(-1)); }
void tela_soltar(void) { esp_lv_adapter_unlock(); }
void tela_brilho(int pct) { bsp_display_brightness_set(pct); }

void tela_apagar(void)
{
    tela_brilho(0);
    // 0x28 desliga a imagem e 0x10 poe o painel para dormir; 0x02 e o "escreva" do QSPI.
    esp_lcd_panel_io_tx_param(s_io, 0x02 << 24 | 0x28 << 8, NULL, 0);
    esp_lcd_panel_io_tx_param(s_io, 0x02 << 24 | 0x10 << 8, NULL, 0);
    vTaskDelay(pdMS_TO_TICKS(120));
}
