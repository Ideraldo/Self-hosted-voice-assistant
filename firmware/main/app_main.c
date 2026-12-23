// Ideraldinho na caixinha: um cliente fino do gateway.
//
// A placa grava, manda, recebe e toca; transcricao, modelo e voz ficam no
// servidor, nos mesmos enderecos que o cliente web usa (/stt, /ws, /tts).
#include "ajustes.h"
#include "assistente.h"
#include "driver/gpio.h"
#include "energia.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "portal.h"
#include "rede.h"
#include "rosto.h"
#include "som.h"
#include "tarefas.h"

static const char *TAG = "ideraldinho";

#define PASSO_MS 30
#define SEGURAR (800 / PASSO_MS)
#define SEGURAR_DESLIGAR (3000 / PASSO_MS)
#define BOTAO_KEY GPIO_NUM_18   // "+/KEY": aumenta o volume; segurar mostra ou esconde o debug;
                                // segurar ao ligar refaz a configuracao
#define BOTAO_BOOT GPIO_NUM_0   // "BOOT/-": diminui o volume; segurar 3 s desliga
#define BOTAO_PWR GPIO_NUM_16   // o do meio, invertido por um transistor: 1 = apertado. Um toque
                                // troca entre atender pelo nome e pelo toque na tela; quem reinicia,
                                // segurando 4 s, e o chip de energia (energia.c)

static volatile bool s_com_som;  // antes disso o volume nao tem em que mexer

static void vigiar_botoes(void *arg)
{
    (void)arg;
    int mais = 0, menos = 0, meio = -1;   // -1: ainda e o aperto que ligou o aparelho
    for (;;) {
        // Os dois so valem ao soltar: antes disso ainda pode ser um segurar.
        if (!gpio_get_level(BOTAO_KEY)) {
            if (++mais == SEGURAR) rosto_debug_alternar();
        } else {
            if (mais > 0 && mais < SEGURAR && s_com_som) assistente_volume(+10);
            mais = 0;
        }

        if (!gpio_get_level(BOTAO_BOOT)) {
            if (++menos == SEGURAR) rosto_por_cima("Continue segurando\npara desligar");
            if (menos == SEGURAR_DESLIGAR) {
                rosto_por_cima("Desligando\n\nO botao do meio liga de novo");
                vTaskDelay(pdMS_TO_TICKS(1200));
                if (!energia_desligar()) rosto_por_cima("Nao consegui desligar");
            }
        } else {
            if (menos >= SEGURAR) rosto_por_cima(NULL);
            else if (menos > 0 && s_com_som) assistente_volume(-10);
            menos = 0;
        }
        if (gpio_get_level(BOTAO_PWR)) {
            if (meio >= 0 && ++meio == SEGURAR) rosto_por_cima("Continue segurando\npara reiniciar");
        } else {
            if (meio >= SEGURAR) {
                rosto_por_cima(NULL);
            } else if (meio > 0 && s_com_som) {
                rosto_por_cima(assistente_modo_alternar() ? "Me chame:\nIderaldinho" : "Toque na tela\npara falar");
                vTaskDelay(pdMS_TO_TICKS(1500));
                rosto_por_cima(NULL);
            }
            meio = 0;
        }
        vTaskDelay(pdMS_TO_TICKS(PASSO_MS));
    }
}

void app_main(void)
{
    energia_espiar();     // acordou so para espiar? volta a dormir aqui mesmo
    ajustes_iniciar();
    if (energia_quieto()) rosto_escuro();
    rosto_iniciar(assistente_toque);
    energia_iniciar();

    gpio_config_t botoes = {
        .pin_bit_mask = BIT64(BOTAO_KEY) | BIT64(BOTAO_BOOT),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&botoes);
    const gpio_config_t meio = {.pin_bit_mask = BIT64(BOTAO_PWR), .mode = GPIO_MODE_INPUT};
    gpio_config(&meio);

    rede_iniciar();

    ajustes_t ajustes;
    // Dormindo, o mesmo botao serve para acordar: ai nao apaga nada.
    bool refazer = !energia_dormia() && gpio_get_level(BOTAO_KEY) == 0;
    // Ja aqui: desligar tem que funcionar no portal e sem Wi-Fi.
    xTaskCreate(vigiar_botoes, "botoes", 4096, NULL, 4, NULL);
    if (refazer) ajustes_apagar();
    if (refazer || !ajustes_ler(&ajustes)) {
        ESP_LOGI(TAG, "sem configuracao: abrindo o portal");
        portal_rodar();
    }

    som_iniciar();
    s_com_som = true;
    energia_pode_dormir();

    // Acordando do sono, o rosto de olhos fechados ja diz tudo.
    if (!energia_dormia()) rosto_aviso("Entrando no Wi-Fi\n%s", ajustes.ssid);
    rede_conectar(ajustes.ssid, ajustes.senha);
    // Do sono ele segue mesmo sem Wi-Fi: o alarme nao depende de internet.
    if (energia_dormia()) rede_esperar(8000);
    else while (!rede_esperar(20000)) {
        rosto_aviso("Sem Wi-Fi: %s\n\nSegure o botao KEY ao ligar\npara configurar de novo.", ajustes.ssid);
    }
    tarefas_iniciar();
    if (!energia_dormia()) rosto_aviso("Procurando o gateway");

    assistente_rodar(&ajustes);
}
