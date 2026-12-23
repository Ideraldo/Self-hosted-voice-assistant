// IMA ADPCM em blocos, o formato 0x11 do WAV: 4 bits por amostra em vez de 16.
// A voz pela metade da metade do Wi-Fi. Conta pura, testada no PC
// (tests/test_firmware_adpcm.py).
#pragma once
#include <stddef.h>
#include <stdint.h>

#define ADPCM_BLOCO_MAX 1024
#define ADPCM_AMOSTRAS(bloco) (((bloco) - 4) * 2 + 1)   // num bloco mono

// Abre um bloco mono de `n` bytes (o ultimo pode vir curto). Devolve quantas amostras.
int adpcm_abrir(const uint8_t *bloco, int n, int16_t *pcm);

// Um WAV mono inteiro em ADPCM. `saida` precisa de adpcm_tamanho(n). Devolve os bytes.
size_t adpcm_tamanho(size_t amostras);
size_t adpcm_wav(const int16_t *pcm, size_t amostras, int taxa, uint8_t *saida);
