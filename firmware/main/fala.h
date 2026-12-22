// Quando a pessoa comecou e quando terminou de falar. Conta pura, sem nada da
// placa: por isso tests/test_firmware_fala.py consegue testa-la no PC.
#pragma once
#include <stdbool.h>

#define FALA_BLOCO_MS 20
#define FALA_SILENCIO_MS 1600   // silencio depois da fala = terminou
#define FALA_NINGUEM_MS 7000    // ninguem falou nada
#define FALA_JANELA 100         // 2 s de blocos

typedef enum { FALA_SEGUE, FALA_TERMINOU, FALA_NINGUEM } fala_t;

typedef struct {
    float janela[FALA_JANELA];
    int n, pos;
    float nivel, piso, limiar, pico;
    int seguidos, ms, silencio_ms;
    bool falou;
} fala_estado_t;

void fala_iniciar(fala_estado_t *f);
fala_t fala_bloco(fala_estado_t *f, float rms);
