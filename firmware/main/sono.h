// Quando dormir de verdade e quando acordar sozinho. Conta pura, testada no PC
// (tests/test_firmware_sono.py). Quem apaga e acorda a placa e energia.c.
#pragma once
#include <stdbool.h>
#include <stdint.h>

#define SONO_PARADO_NOITE_S (10 * 60)
#define SONO_PARADO_DIA_S (30 * 60)
#define SONO_PARADO_QUIETO_S 60      // acordou so para acertar o relogio
#define SONO_ALARME_PERTO_S (15 * 60)
#define SONO_ESPIAR_S (5 * 60)       // dormindo, olha se puseram o cabo

bool sono_noite(int hora);           // das 23h as 7h
// Na tomada ele nunca apaga: continua atendendo pelo nome.
bool sono_hora(bool cabo, bool noite, bool quieto, int parado_s);

// `proximo`: o proximo alarme, em segundos desde 1970; 0 = nenhum.
bool sono_cabe(int64_t agora, int64_t proximo);
// Quando religar antes do alarme; 0 = nao precisa. Folgado de proposito: dormindo
// o relogio da placa erra alguns por cento, e religar acerta pela internet.
int64_t sono_despertar(int64_t agora, int64_t proximo);
// Quantos segundos dormir ate a proxima espiada.
int64_t sono_cochilo(int64_t agora, int64_t despertar);
