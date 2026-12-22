// Ideraldinho na caixinha: um cliente fino do gateway.
//
// A placa grava, manda, recebe e toca; transcricao, modelo e voz ficam no
// servidor, nos mesmos enderecos que o cliente web usa (/stt, /ws, /tts).
#include "ajustes.h"
#include "assistente.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "portal.h"
#include "rede.h"
#include "rosto.h"
#include "som.h"

static const char *TAG = "ideraldinho";

#define SEGURAR 27             // passos de 30 ms: segurar por 0,8 s
#define BOTAO_KEY GPIO_NUM_18   // "+/KEY": aumenta o volume; segurar mostra ou esconde o debug;
                                // segurar ao ligar refaz a configuracao
#define BOTAO_BOOT GPIO_NUM_0   // "BOOT/-": diminui o volume

static void vigiar_botoes(void *arg)
{
    (void)arg;
    int key = 0;
    bool menos_antes = false;
    for (;;) {
        bool menos = !gpio_get_level(BOTAO_BOOT);
        if (menos && !menos_antes) assistente_volume(-10);
        menos_antes = menos;

        // O "+" so vale ao soltar: antes disso ainda pode ser um segurar.
        if (!gpio_get_level(BOTAO_KEY)) {
            if (++key == SEGURAR) rosto_debug_alternar();
        } else {
            if (key > 0 && key < SEGURAR) assistente_volume(+10);
            key = 0;
        }
        vTaskDelay(pdMS_TO_TICKS(30));
    }
}

void app_main(void)
{
    ajustes_iniciar();
    rosto_iniciar(assistente_toque);

    gpio_config_t botoes = {
        .pin_bit_mask = BIT64(BOTAO_KEY) | BIT64(BOTAO_BOOT),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&botoes);

    rede_iniciar();

    ajustes_t ajustes;
    bool refazer = gpio_get_level(BOTAO_KEY) == 0;
    if (refazer) ajustes_apagar();
    if (refazer || !ajustes_ler(&ajustes)) {
        ESP_LOGI(TAG, "sem configuracao: abrindo o portal");
        portal_rodar();
    }

    som_iniciar();

    rosto_aviso("Entrando no Wi-Fi\n%s", ajustes.ssid);
    rede_conectar(ajustes.ssid, ajustes.senha);
    while (!rede_esperar(20000)) {
        rosto_aviso("Sem Wi-Fi: %s\n\nSegure o botao KEY ao ligar\npara configurar de novo.", ajustes.ssid);
    }
    rosto_aviso("Procurando o gateway");

    xTaskCreate(vigiar_botoes, "botoes", 4096, NULL, 4, NULL);
    assistente_rodar(&ajustes);
}
