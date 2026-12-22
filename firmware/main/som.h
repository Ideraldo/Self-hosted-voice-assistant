// Microfone e alto-falante. A placa tem um barramento I2S so para os dois, e
// eles nunca trabalham ao mesmo tempo aqui: ou ele ouve, ou ele fala.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define SOM_TAXA_DE_GRAVACAO 16000  // o que o Whisper do gateway quer

typedef enum {
    GRAVACAO_COM_FALA,
    GRAVACAO_SEM_FALA,   // ninguem falou: nao e erro, so nao ha o que mandar
    GRAVACAO_FALHOU,
} gravacao_t;

void som_iniciar(void);

// Grava em `pcm` (16 bits, mono, 16 kHz) ate a pessoa parar de falar, ate
// `*parar` virar true, ou ate encher. Devolve em `*amostras` quanto gravou.
gravacao_t som_gravar(int16_t *pcm, size_t capacidade, size_t *amostras, volatile bool *parar);

// Tocar e em tres tempos, porque o audio chega aos pedacos pela rede.
bool som_tocar_inicio(int taxa, int canais);
void som_tocar(const int16_t *pcm, size_t amostras);  // intercalado, se estereo
void som_tocar_fim(void);
void som_bipe(void);
int som_volume_mudar(int passo);  // devolve o volume novo, de 10 a 100
