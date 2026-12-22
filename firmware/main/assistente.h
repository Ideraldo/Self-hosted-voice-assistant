// O ciclo do aparelho: toque, ouvir, transcrever, mandar, falar a resposta.
#pragma once
#include <stdbool.h>
#include "ajustes.h"

void assistente_toque(void);                    // tela ou botao: curto, nao bloqueia
void assistente_volume(int passo);              // muda, mostra e, se estiver parado, apita
void assistente_rodar(const ajustes_t *ajustes);  // nao retorna
// Troca entre atender pelo nome e so pelo toque. Devolve true se ficou no nome.
bool assistente_modo_alternar(void);
