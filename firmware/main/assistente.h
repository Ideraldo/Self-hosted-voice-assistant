// O ciclo do aparelho: toque, ouvir, transcrever, mandar, falar a resposta.
#pragma once
#include <stdbool.h>
#include "agenda.h"
#include "ajustes.h"

void assistente_toque(void);                    // tela ou botao: curto, nao bloqueia
void assistente_volume(int passo);              // muda, mostra e, se estiver parado, apita
void assistente_rodar(const ajustes_t *ajustes);  // nao retorna
// Troca entre atender pelo nome e so pelo toque. Devolve true se ficou no nome.
bool assistente_modo_alternar(void);

// De qualquer tarefa. Tocam assim que ele terminar o que estiver fazendo.
void assistente_vencido(const agenda_item_t *item);   // timer, alarme ou lembrete na hora
void assistente_dizer(const char *texto);             // uma frase que nao veio do gateway
// Pede para dormir de verdade quando nao houver conversa; false = ele ainda nao
// esta rodando, e quem pediu pode dormir direto.
bool assistente_dormir(void);
