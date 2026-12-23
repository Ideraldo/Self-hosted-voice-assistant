#include "adpcm.h"
#include <string.h>

#define BLOCO 512
#define CABECALHO 48

static const int8_t AJUSTE[8] = {-1, -1, -1, -1, 2, 4, 6, 8};
static const int16_t PASSO[89] = {
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97,
    107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796,
    876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428,
    4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350,
    22385, 24623, 27086, 29794, 32767};

static int entre(int v, int menor, int maior) { return v < menor ? menor : v > maior ? maior : v; }

// O passo comum aos dois lados: quem comprime segue o que quem abre vai ouvir.
static void andar(int *valor, int *indice, int nibble)
{
    int passo = PASSO[*indice], d = passo >> 3;
    if (nibble & 4) d += passo;
    if (nibble & 2) d += passo >> 1;
    if (nibble & 1) d += passo >> 2;
    *valor = entre(nibble & 8 ? *valor - d : *valor + d, -32768, 32767);
    *indice = entre(*indice + AJUSTE[nibble & 7], 0, 88);
}

int adpcm_abrir(const uint8_t *b, int n, int16_t *pcm)
{
    if (n < 4) return 0;
    int valor = (int16_t)(b[0] | b[1] << 8), indice = entre(b[2], 0, 88), k = 0;
    pcm[k++] = valor;
    for (int i = 4; i < n; i++) {
        andar(&valor, &indice, b[i] & 15);
        pcm[k++] = valor;
        andar(&valor, &indice, b[i] >> 4);
        pcm[k++] = valor;
    }
    return k;
}

size_t adpcm_tamanho(size_t amostras)
{
    const size_t por = ADPCM_AMOSTRAS(BLOCO);
    return CABECALHO + (amostras + por - 1) / por * BLOCO;
}

static void u16(uint8_t *p, unsigned v) { p[0] = v; p[1] = v >> 8; }
static void u32(uint8_t *p, uint32_t v) { u16(p, v); u16(p + 2, v >> 16); }

size_t adpcm_wav(const int16_t *pcm, size_t amostras, int taxa, uint8_t *s)
{
    const int por = ADPCM_AMOSTRAS(BLOCO);
    size_t total = adpcm_tamanho(amostras);
    memset(s, 0, total);
    memcpy(s, "RIFF", 4); u32(s + 4, total - 8); memcpy(s + 8, "WAVEfmt ", 8); u32(s + 16, 20);
    u16(s + 20, 0x11); u16(s + 22, 1); u32(s + 24, taxa); u32(s + 28, (uint32_t)taxa * BLOCO / por);
    u16(s + 32, BLOCO); u16(s + 34, 4); u16(s + 36, 2); u16(s + 38, por);
    memcpy(s + 40, "data", 4); u32(s + 44, total - CABECALHO);

    int indice = 0;
    uint8_t *b = s + CABECALHO;
    for (size_t i = 0; i < amostras; i += por, b += BLOCO) {
        int valor = pcm[i];
        u16(b, (uint16_t)valor);
        b[2] = indice;
        for (int k = 1; k < por; k++) {
            int alvo = i + k < amostras ? pcm[i + k] : 0;
            int d = alvo - valor, passo = PASSO[indice], nibble = d < 0 ? 8 : 0;
            if (d < 0) d = -d;
            if (d >= passo) { nibble |= 4; d -= passo; }
            if (d >= passo >> 1) { nibble |= 2; d -= passo >> 1; }
            if (d >= passo >> 2) nibble |= 1;
            andar(&valor, &indice, nibble);
            b[4 + (k - 1) / 2] |= nibble << ((k - 1) % 2 * 4);
        }
    }
    return total;
}
