#include "chamado.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>
#ifndef CHAMADO_SEM_REDE     // o treino compila so as faixas, antes de haver rede
#include "chamado_pesos.h"
#endif

#define PI 3.14159265358979f
#define JANELA 512            // 32 ms, com 12 ms do passo anterior
#define BINS (JANELA / 2 + 1)

static float s_seno[JANELA / 2], s_cosseno[JANELA / 2], s_hann[JANELA];
static uint16_t s_troca[JANELA];
static float s_som[JANELA], s_ruido[CHAMADO_FAIXAS];
static bool s_novo;

static float mel(float hz) { return 1127.0f * logf(1 + hz / 700); }

static void fft(float *re, float *im)
{
    for (int i = 0; i < JANELA; i++) {
        int j = s_troca[i];
        if (j > i) {
            float t = re[i]; re[i] = re[j]; re[j] = t;
            t = im[i]; im[i] = im[j]; im[j] = t;
        }
    }
    for (int n = 2; n <= JANELA; n *= 2) {
        int meio = n / 2, passo = JANELA / n;
        for (int i = 0; i < JANELA; i += n) {
            for (int k = 0; k < meio; k++) {
                float c = s_cosseno[k * passo], s = s_seno[k * passo];
                int a = i + k, b = a + meio;
                float r = re[b] * c + im[b] * s, m = im[b] * c - re[b] * s;
                re[b] = re[a] - r; im[b] = im[a] - m;
                re[a] += r; im[a] += m;
            }
        }
    }
}

// Cada faixa e um triangulo entre a anterior e a seguinte, na escala mel.
static float s_corte[CHAMADO_FAIXAS + 2];

void chamado_faixas(const int16_t *pcm, float *faixas)
{
    static float re[JANELA], im[JANELA];
    memmove(s_som, s_som + CHAMADO_PASSO, (JANELA - CHAMADO_PASSO) * sizeof(float));
    for (int i = 0; i < CHAMADO_PASSO; i++) s_som[JANELA - CHAMADO_PASSO + i] = pcm[i] / 32768.0f;

    float media = 0;          // o microfone tem um desvio constante
    for (int i = 0; i < JANELA; i++) media += s_som[i];
    media /= JANELA;
    for (int i = 0; i < JANELA; i++) { re[i] = (s_som[i] - media) * s_hann[i]; im[i] = 0; }
    fft(re, im);

    for (int f = 0; f < CHAMADO_FAIXAS; f++) {
        float a = s_corte[f], b = s_corte[f + 1], c = s_corte[f + 2], soma = 0;
        for (int k = (int)a + 1; k < c && k < BINS; k++) {
            float p = k < b ? (k - a) / (b - a) : (c - k) / (c - b);
            soma += p * (re[k] * re[k] + im[k] * im[k]);
        }
        // PCEN: divide pelo barulho que esta faixa vem tendo. Falar baixo ou
        // alto, com ou sem ventilador, fica parecido para a rede.
        if (s_novo) s_ruido[f] = soma;
        s_ruido[f] += 0.04f * (soma - s_ruido[f]);
        faixas[f] = sqrtf(soma / powf(s_ruido[f] + 1e-6f, 0.95f) + 2) - 1.41421356f;
    }
    s_novo = false;
}

#ifndef CHAMADO_SEM_REDE
// Cinco convolucoes causais: cada uma so olha para tras, e guarda em `s_antes`
// o que ainda vai precisar. Por isso um passo custa sempre o mesmo.
#define TAM(d) ((CHAMADO_K - 1) * (d) + 1)
static float s_antes0[CHAMADO_K0][CHAMADO_FAIXAS];
// 34 KB: por malloc, que na placa cai na PSRAM e poupa a RAM interna.
static float (*s_antes)[TAM(CHAMADO_MAIOR_SALTO)][CHAMADO_CANAIS];
static int s_t0, s_t[CHAMADO_BLOCOS];

// Os pesos grandes ficam em 8 bits na flash; a escala do canal entra no fim.
static float rede(const float *faixas)
{
    static float x[CHAMADO_CANAIS], y[CHAMADO_CANAIS];
    memcpy(s_antes0[s_t0], faixas, sizeof(s_antes0[0]));
    for (int c = 0; c < CHAMADO_CANAIS; c++) {
        float soma = 0;
        for (int k = 0; k < CHAMADO_K0; k++) {
            const float *e = s_antes0[(s_t0 + 1 + k) % CHAMADO_K0];
            const int8_t *w = &P_W0[c][k * CHAMADO_FAIXAS];
            for (int f = 0; f < CHAMADO_FAIXAS; f++) soma += w[f] * e[f];
        }
        soma = soma * P_E0[c] + P_B0[c];
        x[c] = soma > 0 ? soma : 0;
    }
    s_t0 = (s_t0 + 1) % CHAMADO_K0;

    for (int b = 0; b < CHAMADO_BLOCOS; b++) {
        int d = P_SALTO[b], tam = TAM(d);
        memcpy(s_antes[b][s_t[b]], x, sizeof(x));
        for (int c = 0; c < CHAMADO_CANAIS; c++) y[c] = P_BD[b][c];
        for (int k = 0; k < CHAMADO_K; k++) {
            const float *e = s_antes[b][(s_t[b] + 1 + k * d) % tam];
            for (int c = 0; c < CHAMADO_CANAIS; c++) y[c] += P_WD[b][k][c] * e[c];
        }
        for (int c = 0; c < CHAMADO_CANAIS; c++) if (y[c] < 0) y[c] = 0;
        s_t[b] = (s_t[b] + 1) % tam;
        for (int c = 0; c < CHAMADO_CANAIS; c++) {
            float soma = 0;
            const int8_t *w = P_WP[b][c];
            for (int i = 0; i < CHAMADO_CANAIS; i++) soma += w[i] * y[i];
            soma = soma * P_EP[b][c] + P_BP[b][c];
            x[c] += soma > 0 ? soma : 0;
        }
    }
    float soma = P_BF;
    for (int c = 0; c < CHAMADO_CANAIS; c++) soma += P_WF[c] * x[c];
    return 1 / (1 + expf(-soma));
}

#define JUNTA 5               // 100 ms: um estalo isolado nao e um nome
#define DESCANSO 75           // 1,5 s sem repetir o aviso
#define AQUECE 40             // 0,8 s ate o ruido de fundo ser conhecido
static float s_ultimas[JUNTA];
static int s_u, s_descanso;

float chamado_ouvir(const int16_t *pcm)
{
    float faixas[CHAMADO_FAIXAS];
    chamado_faixas(pcm, faixas);
    return rede(faixas);
}

bool chamado_confirmar(float certeza, float limiar)
{
    s_ultimas[s_u] = certeza;
    s_u = (s_u + 1) % JUNTA;
    if (s_descanso > 0) { s_descanso--; return false; }
    float soma = 0;
    for (int i = 0; i < JUNTA; i++) soma += s_ultimas[i];
    if (soma / JUNTA < limiar) return false;
    s_descanso = DESCANSO;
    return true;
}
#endif

void chamado_zerar(void)
{
    memset(s_som, 0, sizeof(s_som));
    memset(s_ruido, 0, sizeof(s_ruido));
    s_novo = true;
#ifndef CHAMADO_SEM_REDE
    memset(s_antes0, 0, sizeof(s_antes0));
    memset(s_antes, 0, CHAMADO_BLOCOS * sizeof(s_antes[0]));
    memset(s_t, 0, sizeof(s_t));
    memset(s_ultimas, 0, sizeof(s_ultimas));
    s_t0 = s_u = 0;
    s_descanso = AQUECE;
#endif
}

bool chamado_preparar(void)
{
    for (int i = 0; i < JANELA; i++) {
        s_hann[i] = 0.5f - 0.5f * cosf(2 * PI * i / JANELA);
        int j = 0;
        for (int b = 1, k = i; b < JANELA; b *= 2, k >>= 1) j = j * 2 + (k & 1);
        s_troca[i] = j;
    }
    for (int i = 0; i < JANELA / 2; i++) {
        s_seno[i] = sinf(2 * PI * i / JANELA);
        s_cosseno[i] = cosf(2 * PI * i / JANELA);
    }
    float de = mel(100), ate = mel(7600);
    for (int f = 0; f < CHAMADO_FAIXAS + 2; f++) {
        float hz = 700 * (expf((de + (ate - de) * f / (CHAMADO_FAIXAS + 1)) / 1127) - 1);
        s_corte[f] = hz * JANELA / 16000;
        // As faixas graves sao mais finas que um bin: abre ate caber um.
        if (f > 0 && s_corte[f] < s_corte[f - 1] + 1) s_corte[f] = s_corte[f - 1] + 1;
    }
#ifndef CHAMADO_SEM_REDE
    if (!s_antes) s_antes = malloc(CHAMADO_BLOCOS * sizeof(s_antes[0]));
    if (!s_antes) return false;
#endif
    chamado_zerar();
    return true;
}
