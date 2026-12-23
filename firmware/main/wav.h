// O cabecalho de um WAV. Conta pura, testada no PC (tests/test_firmware_wav.py).
#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    int taxa, canais;
    int dados;   // onde comeca o som
    int bloco;   // 0 = PCM de 16 bits; senao, bytes de cada bloco ADPCM (mono)
} wav_t;

// false = ainda nao chegou o cabecalho inteiro, ou nao e um formato que ele toca.
bool wav_ler(const uint8_t *b, int n, wav_t *w);
