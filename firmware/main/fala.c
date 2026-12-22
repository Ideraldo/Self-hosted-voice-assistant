#include "fala.h"
#include <string.h>

#define LIMIAR_MINIMO 120.0f
#define RAZAO 2.5f        // fala = tanto acima do ruido do ambiente
#define BLOCOS_PARA_VALER 3   // um clique na mesa nao e fala

void fala_iniciar(fala_estado_t *f)
{
    memset(f, 0, sizeof(*f));
}

fala_t fala_bloco(fala_estado_t *f, float rms)
{
    f->ms += FALA_BLOCO_MS;
    f->nivel = f->n == 0 ? rms : f->nivel * 0.6f + rms * 0.4f;
    if (f->nivel > f->pico) f->pico = f->nivel;

    // O ruido do ambiente e o MENOR nivel dos ultimos 2 s: ate quem fala sem
    // parar respira entre as silabas, e ventilador nao. A versao anterior so
    // aprendia o ruido abaixo do limiar, entao num quarto barulhento ela nunca
    // aprendia e gravava ate encher.
    f->janela[f->pos] = f->nivel;
    f->pos = (f->pos + 1) % FALA_JANELA;
    if (f->n < FALA_JANELA) f->n++;
    f->piso = f->janela[0];
    for (int i = 1; i < f->n; i++) if (f->janela[i] < f->piso) f->piso = f->janela[i];

    f->limiar = f->piso * RAZAO;
    if (f->limiar < LIMIAR_MINIMO) f->limiar = LIMIAR_MINIMO;

    if (f->nivel > f->limiar) {
        f->seguidos++;
        if (f->seguidos >= BLOCOS_PARA_VALER) { f->falou = true; f->silencio_ms = 0; }
    } else {
        f->seguidos = 0;
        f->silencio_ms += FALA_BLOCO_MS;
    }

    if (f->falou && f->silencio_ms >= FALA_SILENCIO_MS) return FALA_TERMINOU;
    if (!f->falou && f->ms >= FALA_NINGUEM_MS) return FALA_NINGUEM;
    return FALA_SEGUE;
}
