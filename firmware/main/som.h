// Microfone e alto-falante. A placa tem um barramento I2S so para os dois, e
// eles nunca trabalham ao mesmo tempo aqui: ou ele ouve, ou ele fala.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "fala.h"

#define SOM_TAXA_DE_GRAVACAO 16000  // o que o Whisper do gateway quer

typedef enum {
    GRAVACAO_COM_FALA,
    GRAVACAO_SEM_FALA,   // ninguem falou: nao e erro, so nao ha o que mandar
    GRAVACAO_FALHOU,
} gravacao_t;

void som_iniciar(void);
void som_desligar(void);   // antes de dormir: codecs e amplificador parados

// Um bloco do microfone (FALA_BLOCO_MS, mono, 16 kHz), ja aberto por
// som_escutar. Com o nivel dele em `*nivel`. false = o microfone falhou.
bool som_escutar(void);
bool som_bloco(int16_t *mono, float *nivel);

// Grava em `pcm` (16 bits, mono, 16 kHz) ate a pessoa parar de falar, ate
// `*parar` virar true, ou ate encher. Devolve em `*amostras` quanto gravou.
// `fundo` NULL: comecou por um toque. Senao o microfone ja estava aberto: as
// `*amostras` que vierem em `pcm` sao o que foi dito ate aqui, e `fundo` e o
// barulho do quarto que ja se conhece.
gravacao_t som_gravar(int16_t *pcm, size_t capacidade, size_t *amostras, volatile bool *parar,
                     const fala_estado_t *fundo);

// Tocar e em tres tempos, porque o audio chega aos pedacos pela rede.
bool som_tocar_inicio(int taxa, int canais);
void som_tocar(const int16_t *pcm, size_t amostras);  // intercalado, se estereo
void som_tocar_fim(void);
void som_bipe(void);
// Uma rodada do alarme, ~1,5 s. `forca` 0 a 1; o volume geral e ignorado se estiver
// baixo demais para acordar alguem.
void som_alarme(float forca, volatile bool *parar);
// Um toque so, para o lembrete.
void som_aviso(void);
int som_volume_mudar(int passo);  // devolve o volume novo, de 10 a 100
