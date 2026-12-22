// O rosto: a caixinha impressa ja e o corpo, com bracos e pernas, entao a tela
// inteira e so olhos e boca. Cada estado tem cor, olhar e boca proprios, para
// ser reconhecido do outro lado do quarto.
#pragma once
#include <stdbool.h>
#include <stdint.h>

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

// Um recado passageiro por cima do aviso; NULL devolve o que estava antes.
void rosto_por_cima(const char *texto);

// Modo debug: cada passo do turno sai pela USB e, com o debug ligado, em tres
// linhas embaixo do rosto. O `vivo` troca a ultima linha em vez de somar outra.
void rosto_depurar(const char *formato, ...) __attribute__((format(printf, 1, 2)));
void rosto_depurar_vivo(const char *formato, ...) __attribute__((format(printf, 1, 2)));
void rosto_debug_alternar(void);
void rosto_volume(int volume);  // barra de volume por um instante
void rosto_nivel(int pct);      // 0-100: a voz dele abre a boca, a da pessoa move as barras
void rosto_bateria(int pct, bool carregando, bool cabo);  // pct -1 = sem bateria
void rosto_escutando(bool sim);  // microfone aberto a espera do nome: tres barrinhas no canto
uint32_t rosto_quadros(void);   // cresce enquanto a tela esta viva
