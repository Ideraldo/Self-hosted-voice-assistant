// "Ideraldinho": ouve o microfone e diz quando chamaram pelo nome. Conta pura,
// sem nada da placa: o treino (lab/wakeword/caixinha) e os testes rodam este
// mesmo arquivo no PC, entao o que se mediu la e o que roda aqui.
#pragma once
#include <stdbool.h>
#include <stdint.h>

#define CHAMADO_PASSO 320     // amostras por passo: 20 ms a 16 kHz
#define CHAMADO_FAIXAS 40     // faixas de frequencia por passo

// Uma vez, antes de tudo. false = sem memoria.
bool chamado_preparar(void);
// Esquece o que ouviu. Chamar sempre que o microfone abrir.
void chamado_zerar(void);
// Entrega 20 ms de audio (mono, 16 kHz) e devolve a certeza, de 0 a 1.
float chamado_ouvir(const int16_t *pcm);
// So a primeira metade: o som vira faixas de frequencia. E o que o treino usa.
void chamado_faixas(const int16_t *pcm, float *faixas);
// O nome foi dito? Junta a certeza de alguns passos e nao repete o aviso.
bool chamado_confirmar(float certeza, float limiar);
