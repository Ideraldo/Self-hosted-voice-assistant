// O rosto: o mesmo personagem do cliente web (gateway/web/index.html),
// desenhado na mesma grade de 32 x 25, com um quadrado de 15 px por unidade.
#pragma once

typedef enum {
    ROSTO_FORA_DO_AR,  // sem Wi-Fi ou sem gateway: apagado, de olhos fechados
    ROSTO_PARADO,
    ROSTO_OUVINDO,
    ROSTO_PENSANDO,
    ROSTO_FALANDO,
} rosto_estado_t;

// `ao_toque` roda na tarefa da tela: tem que ser curto e nao pode bloquear.
void rosto_iniciar(void (*ao_toque)(void));
void rosto_estado(rosto_estado_t estado);
void rosto_alegre(void);    // um instante de olhos sorrindo
void rosto_confuso(void);   // um instante de "nao entendi"
// Texto por cima do rosto. So para a configuracao inicial; "" tira o texto.
void rosto_aviso(const char *formato, ...) __attribute__((format(printf, 1, 2)));
