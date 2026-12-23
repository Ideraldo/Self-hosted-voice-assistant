#include "wav.h"
#include <string.h>
#include "adpcm.h"

static uint32_t u32(const uint8_t *p)
{
    return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24;
}

bool wav_ler(const uint8_t *b, int n, wav_t *w)
{
    if (n < 12 || memcmp(b, "RIFF", 4) || memcmp(b + 8, "WAVE", 4)) return false;
    bool formato = false;
    for (int i = 12; i + 8 <= n;) {
        uint32_t tam = u32(b + i + 4);
        if (memcmp(b + i, "data", 4) == 0) {
            w->dados = i + 8;
            return formato;
        }
        if (tam > (uint32_t)(n - i - 8)) return false;
        if (memcmp(b + i, "fmt ", 4) == 0 && tam >= 16) {
            const uint8_t *f = b + i + 8;
            w->canais = f[2] | f[3] << 8;
            w->taxa = (int)u32(f + 4);
            int bits = f[14] | f[15] << 8;
            bool adpcm = (f[0] | f[1] << 8) == 0x11;
            w->bloco = adpcm ? f[12] | f[13] << 8 : 0;
            if (adpcm && (bits != 4 || w->canais != 1 || w->bloco < 32 || w->bloco > ADPCM_BLOCO_MAX)) return false;
            if (!adpcm && bits != 16) return false;
            if (w->canais < 1 || w->canais > 2 || w->taxa < 8000 || w->taxa > 48000) return false;
            formato = true;
        }
        i += 8 + tam + (tam & 1);
    }
    return false;
}
