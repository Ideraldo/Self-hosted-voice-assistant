// O rosto no PC: compila o mesmo rosto.c da placa e grava quadros em RGB565.
// Uso: simulador <cena> <saida.raw>   (gerar.py chama isto e monta PNG e GIF)
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "lvgl.h"
#include "rosto.h"
#include "tela.h"

static uint16_t s_painel[480 * 480];
static uint16_t s_faixa[2][480 * 20];
static uint32_t s_ms;
static int s_pct = 90;

static uint32_t relogio(void) { return s_ms; }

// Como a placa: so as faixas que mudaram chegam ao painel, e o resto fica.
static void mandar(lv_display_t *d, const lv_area_t *a, uint8_t *px)
{
    int w = lv_area_get_width(a);
    for (int y = a->y1; y <= a->y2; y++, px += w * 2) memcpy(&s_painel[y * 480 + a->x1], px, w * 2);
    lv_display_flush_ready(d);
}

static void arredondar(lv_event_t *e)
{
    lv_area_t *a = lv_event_get_param(e);
    a->x1 &= ~1; a->y1 &= ~1; a->x2 |= 1; a->y2 |= 1;
}

void tela_iniciar(void)
{
    lv_init();
    lv_tick_set_cb(relogio);
    lv_display_t *d = lv_display_create(480, 480);
    lv_display_set_flush_cb(d, mandar);
    lv_display_set_buffers(d, s_faixa[0], s_faixa[1], sizeof(s_faixa[0]), LV_DISPLAY_RENDER_MODE_PARTIAL);
    lv_display_add_event_cb(d, arredondar, LV_EVENT_INVALIDATE_AREA, NULL);
}
void tela_travar(void) {}
void tela_soltar(void) {}
void tela_brilho(int pct) { s_pct = pct; }
void tela_apagar(void) {}

static void rodar(int ms, FILE *saida)
{
    for (int fim = s_ms + ms; (int)s_ms < fim;) {
        s_ms += 5;
        lv_timer_handler();
        if (saida && s_ms % 40 == 0) fwrite(s_painel, sizeof(s_painel), 1, saida);
    }
}

// Uma voz inventada: silabas de tamanhos diferentes e pausas entre palavras.
static int voz(int i)
{
    float silaba = fabsf(sinf(i * 0.31f)) * (0.6f + 0.4f * sinf(i * 0.077f));
    return (i / 9) % 6 == 5 ? 0 : (int)(100 * silaba);
}

static void falar(int ms, FILE *f)
{
    for (int i = 0; i < ms / 40; i++) { rosto_nivel(voz(i)); rodar(40, f); }
    rosto_nivel(0);
}

int main(int argc, char **argv)
{
    if (argc != 3) return 1;
    const char *cena = argv[1];
    FILE *f = fopen(argv[2], "wb");
    srand(7);
    rosto_iniciar(NULL);
    rosto_bateria(76, false, false);
    rosto_escutando(true);
    rodar(400, NULL);
    if (strcmp(cena, "desligado") == 0) {
        rodar(3000, f);
    } else if (strcmp(cena, "aviso") == 0) {
        rosto_aviso("Rede: Ideraldinho\nSenha: 48201937\n\nAbra 192.168.4.1");
        rodar(1000, f);
    } else {
        rosto_estado(ROSTO_PARADO);
        rodar(800, NULL);
        if (strcmp(cena, "parado") == 0) rodar(9000, f);
        else if (strcmp(cena, "ouvindo") == 0) { rosto_estado(ROSTO_OUVINDO); rodar(600, f); falar(3000, f); rodar(800, f); }
        else if (strcmp(cena, "pensando") == 0) { rosto_estado(ROSTO_PENSANDO); rodar(3000, f); }
        else if (strcmp(cena, "falando") == 0) { rosto_estado(ROSTO_FALANDO); falar(5000, f); }
        else if (strcmp(cena, "alegre") == 0) { rosto_alegre(); rodar(2400, f); }
        else if (strcmp(cena, "confuso") == 0) { rosto_confuso(); rodar(2400, f); }
        else if (strcmp(cena, "volume") == 0) { rosto_volume(60); rodar(900, f); rosto_estado(ROSTO_FALANDO); rosto_volume(70); falar(2400, f); }
        else if (strcmp(cena, "bateria_baixa") == 0) { rosto_bateria(9, false, false); rodar(1200, f); }
        else if (strcmp(cena, "carregando") == 0) { rosto_bateria(48, true, true); rodar(1200, f); }
        else if (strcmp(cena, "dormindo") == 0) { rodar(296000, NULL); rodar(8000, f); }
        else if (strcmp(cena, "noite") == 0) { rosto_escutando(false); rosto_noite(true); rodar(58000, NULL); rodar(12000, f); fprintf(stderr, "brilho %d%%\n", s_pct); }
        else if (strcmp(cena, "debug") == 0) {
            rosto_debug_alternar();
            rosto_depurar("ouvi: que horas sao?");
            rosto_depurar("digo: Sao seis e onze da noite.");
            rosto_depurar("voz 2.1s, 0 falhas, ram 71k");
            rosto_estado(ROSTO_FALANDO); falar(1600, f);
        } else if (strcmp(cena, "conversa") == 0) {
            rodar(1500, f);
            rosto_escutando(false); rosto_estado(ROSTO_OUVINDO); rodar(400, f); falar(2400, f); rodar(700, f);
            rosto_estado(ROSTO_PENSANDO); rodar(1800, f);
            rosto_estado(ROSTO_FALANDO); falar(4200, f);
            rosto_alegre(); rosto_estado(ROSTO_PARADO); rodar(2600, f);
        } else return 1;
    }
    fclose(f);
    return 0;
}
