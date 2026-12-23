// O chip de energia da placa (AXP2101): bateria, desligar, e o reset pelo
// botao do meio, que e feito pelo proprio chip e por isso funciona ate com o
// programa travado. E o sono: na bateria, parado, a placa apaga de verdade.
#pragma once
#include <stdbool.h>

void energia_iniciar(void);    // depois de tela_iniciar: usa o mesmo I2C e vigia a tela
bool energia_desligar(void);   // corta a energia; o botao do meio liga de novo

// Primeira coisa ao ligar. Dormindo, a placa acorda a cada cinco minutos so para
// ver se puseram o cabo; se nao, volta a dormir aqui e nunca retorna.
void energia_espiar(void);
bool energia_dormia(void);     // ligou agora vindo do sono
bool energia_quieto(void);     // e ninguem pediu: tela apagada e sem bipe
void energia_pode_dormir(void);  // depois do portal: configurando, ele fica acordado
bool energia_quer_dormir(void);
void energia_dormir(void);     // so volta se houver um alarme perto
