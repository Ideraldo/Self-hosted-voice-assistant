// A voz da resposta: baixa cada frase inteira para a PSRAM, em segundo plano,
// enquanto a anterior toca. Assim um soluco do Wi-Fi nao vira gagueira.
#pragma once
#include <stdbool.h>

typedef struct voz voz_t;

void voz_iniciar(void);
void voz_aquecer(void);                            // abre a conexao ja, em segundo plano
voz_t *voz_pedir(const char *texto);               // comeca a baixar; NULL = sem memoria
bool voz_tocar(voz_t *v, volatile bool *parar);    // espera uma folga e toca
void voz_soltar(voz_t *v);                         // sempre, tocada ou nao; aceita NULL
