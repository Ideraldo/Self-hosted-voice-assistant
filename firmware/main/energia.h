// O chip de energia da placa (AXP2101): bateria, desligar, e o reset pelo
// botao do meio, que e feito pelo proprio chip e por isso funciona ate com o
// programa travado.
#pragma once
#include <stdbool.h>

void energia_iniciar(void);    // depois de tela_iniciar: usa o mesmo I2C e vigia a tela
bool energia_desligar(void);   // corta a energia; o botao do meio liga de novo
