idf_component_register(
    SRCS app_main.c ajustes.c portal.c rede.c som.c fala.c chamado.c wav.c adpcm.c voz.c nuvem.c
         agenda.c tarefas.c atualizar.c
         energia.c sono.c tela.c rosto.c assistente.c
    INCLUDE_DIRS .
    PRIV_REQUIRES nvs_flash esp_wifi esp_netif esp_event esp_http_server
                  esp_http_client esp_https_ota app_update esp-tls mbedtls json driver esp_timer)
