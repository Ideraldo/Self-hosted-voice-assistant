#include "rosto.h"
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "esp_log.h"
#include "esp_random.h"
#include "lvgl.h"
#include "tela.h"

#define QUADRO_MS 40
#define S(segundos) ((int)((segundos) * 1000 / QUADRO_MS))

#define COR_FUNDO 0x000000   // no AMOLED, preto e pixel apagado: menos calor e bateria
#define COR_TEXTO 0xeafcff
#define COR_BAIXA 0xff5a5a
#define COR_CARGA 0x5cffa8

#define COR_OURO 0xffb300    // o dente

// Brilho: cheio enquanto conversa, baixo em repouso e quase nada depois de cinco
// minutos, quando ele cochila. AMOLED marca com imagem parada e forte, e o
// aparelho mora num quarto. Em repouso o rosto tambem anda (ver `passear`).
#define BRILHO_ATIVO 90
#define BRILHO_REPOUSO 35
#define BRILHO_SONO 8
#define REPOUSO_APOS S(30)
#define SONO_APOS S(300)
// De noite, no quarto: menos luz em tudo, e o cochilo vem em um minuto.
#define BRILHO_ATIVO_NOITE 45
#define BRILHO_REPOUSO_NOITE 12
#define BRILHO_SONO_NOITE 3
#define SONO_APOS_NOITE S(60)
#define RESPIRA S(4.8)       // dormindo: um ciclo de ar
#define ZES 3

#define OLHO_X 86            // do centro da tela ao centro de cada olho
#define OLHO_Y 200
#define OLHO_W 100
#define OLHO_H 120
#define BOCA_Y 338
#define PALPEBRA 64          // grossura do preto que corta o olho em diagonal
#define SOBRANCELHA 18
#define ORELHAS 4            // duas barras de cada lado: o som chegando

typedef enum { BOCA_SORRISO, BOCA_FALA, BOCA_O, BOCA_PONTOS, BOCA_RETA, BOCA_RONCO } boca_t;

// Tudo o que se move: o alvo muda de uma vez, o valor vai atras dele.
typedef struct { float w, h, x, y; } forma_t;

static void (*s_ao_toque)(void);
static volatile rosto_estado_t s_estado = ROSTO_FORA_DO_AR;
static volatile uint32_t s_pedido_alegre, s_pedido_confuso, s_pedido_volume;
static volatile int s_volume_visto, s_nivel, s_pico, s_bateria = -1;
static volatile bool s_carregando, s_cabo, s_com_aviso, s_escutando;
static volatile bool s_noite, s_sono, s_escuro, s_mexido;
static volatile uint32_t s_mexeu;
static volatile uint32_t s_quadro, s_toque;
static int s_brilho = -1;

static lv_obj_t *s_rosto, *s_olho[2], *s_pupila[2], *s_brilho_olho[2], *s_arco_olho[2];
static lv_obj_t *s_palpebra[2], *s_sobrancelha[2], *s_corte, *s_orelha[ORELHAS], *s_sorriso, *s_boca, *s_dente, *s_ponto[3], *s_z[ZES], *s_lua, *s_lua_corte;
static lv_obj_t *s_texto, *s_debug, *s_volume, *s_volume_cheio, *s_volume_texto;
static lv_obj_t *s_canto, *s_microfone, *s_pilha, *s_pilha_cheia, *s_pilha_bico, *s_pilha_texto;
static forma_t s_f_olho[2], s_v_olho[2];
static lv_point_precise_t s_p_palpebra[2][2], s_p_sobrancelha[2][2], s_p_corte[2];
static float s_ar;           // 0 a 1: quanto ar tem no peito, dormindo
static float s_som;          // o nivel suavizado: sobe rapido, desce quase tao rapido

#define DEBUG_LINHAS 3
#define DEBUG_COLUNAS 44
static volatile bool s_debug_ligado;
static char s_linhas[DEBUG_LINHAS][DEBUG_COLUNAS + 1];
static bool s_ultima_viva;

static lv_obj_t *caixa(lv_obj_t *pai, int w, int h)
{
    lv_obj_t *o = lv_obj_create(pai);
    lv_obj_remove_style_all(o);
    lv_obj_set_size(o, w, h);
    lv_obj_set_clickable(o, false);
    lv_obj_set_scrollable(o, false);
    return o;
}

static lv_obj_t *bloco(lv_obj_t *pai, int w, int h, int raio)
{
    lv_obj_t *o = caixa(pai, w, h);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    lv_obj_set_style_radius(o, raio, 0);
    return o;
}

static lv_obj_t *arco(lv_obj_t *pai, int tamanho, int grossura, int de, int ate)
{
    lv_obj_t *o = lv_arc_create(pai);
    lv_obj_remove_style_all(o);
    lv_obj_set_size(o, tamanho, tamanho);
    lv_obj_set_clickable(o, false);
    lv_arc_set_bg_angles(o, de, ate);
    lv_obj_set_style_arc_width(o, grossura, LV_PART_MAIN);
    lv_obj_set_style_arc_rounded(o, true, LV_PART_MAIN);
    lv_obj_set_style_arc_opa(o, LV_OPA_COVER, LV_PART_MAIN);
    return o;
}

static lv_obj_t *traco(lv_obj_t *pai, int grossura, uint32_t c, bool redondo)
{
    lv_obj_t *o = lv_line_create(pai);
    lv_obj_remove_style_all(o);
    lv_obj_set_clickable(o, false);
    lv_obj_set_style_line_width(o, grossura, 0);
    lv_obj_set_style_line_color(o, lv_color_hex(c), 0);
    lv_obj_set_style_line_opa(o, LV_OPA_COVER, 0);
    lv_obj_set_style_line_rounded(o, redondo, 0);
    return o;
}

static void riscar(lv_obj_t *o, lv_point_precise_t *p, float x1, float y1, float x2, float y2)
{
    lv_point_precise_t n[2] = {{(int)x1, (int)y1}, {(int)x2, (int)y2}};
    if (memcmp(n, p, sizeof(n)) == 0) return;
    memcpy(p, n, sizeof(n));
    lv_line_set_points(o, p, 2);
}

static void ver(lv_obj_t *o, bool visivel) { lv_obj_set_hidden(o, !visivel); }

// Os setters de estilo do LVGL redesenham mesmo quando nada mudou.
static void cor(lv_obj_t *o, uint32_t c)
{
    if (lv_color_to_u32(lv_obj_get_style_bg_color(o, 0)) == (c | 0xff000000)) return;
    lv_obj_set_style_bg_color(o, lv_color_hex(c), 0);
}

static void cor_arco(lv_obj_t *o, uint32_t c)
{
    if (lv_color_to_u32(lv_obj_get_style_arc_color(o, LV_PART_MAIN)) == (c | 0xff000000)) return;
    lv_obj_set_style_arc_color(o, lv_color_hex(c), LV_PART_MAIN);
}

static void por(lv_obj_t *o, float cx, float cy, float w, float h)
{
    int iw = (int)(w + 0.5f), ih = (int)(h + 0.5f);
    lv_obj_set_size(o, iw, ih);
    lv_obj_set_pos(o, (int)(cx - iw / 2.0f + 0.5f), (int)(cy - ih / 2.0f + 0.5f));
}

// Mola: passa um pouco do alvo e volta. E o que faz parecer vivo, e nao slide.
static void mola(float *v, float *vel, float alvo)
{
    *vel = *vel * 0.4f + (alvo - *v) * 0.35f;
    *v += *vel;
    if (fabsf(*vel) < 0.5f && fabsf(alvo - *v) < 0.5f) { *v = alvo; *vel = 0; }
}

static void ir(float *v, float alvo, float passo)
{
    *v += (alvo - *v) * passo;
    if (fabsf(alvo - *v) < 0.5f) *v = alvo;
}

static void montar(void)
{
    lv_obj_t *tela = lv_screen_active();
    lv_obj_set_style_bg_color(tela, lv_color_hex(COR_FUNDO), 0);
    lv_obj_set_style_bg_opa(tela, LV_OPA_COVER, 0);
    lv_obj_set_scrollable(tela, false);

    s_rosto = caixa(tela, 480, 480);
    for (int i = 0; i < 2; i++) {
        s_olho[i] = bloco(s_rosto, OLHO_W, OLHO_H, 32);
        s_pupila[i] = bloco(s_rosto, 44, 60, 22);
        cor(s_pupila[i], COR_FUNDO);
        s_brilho_olho[i] = bloco(s_rosto, 16, 16, 8);
        cor(s_brilho_olho[i], 0xffffff);
        s_arco_olho[i] = arco(s_rosto, 112, 20, 200, 340);
        s_f_olho[i] = (forma_t){OLHO_W, 12, 240 + (i ? OLHO_X : -OLHO_X), OLHO_Y};
    }
    for (int i = 0; i < 2; i++) {
        s_palpebra[i] = traco(s_rosto, PALPEBRA, COR_FUNDO, false);
        s_sobrancelha[i] = traco(s_rosto, SOBRANCELHA, COR_TEXTO, true);
    }
    s_corte = traco(s_rosto, 9, COR_FUNDO, false);   // o risco na sobrancelha
    for (int i = 0; i < ORELHAS; i++) s_orelha[i] = bloco(s_rosto, 16, 40, 8);
    s_sorriso = arco(s_rosto, 170, 18, 40, 112);
    s_boca = bloco(s_rosto, 36, 36, 38);
    s_dente = bloco(s_rosto, 32, 30, 6);
    cor(s_dente, COR_OURO);
    lv_obj_set_style_border_width(s_dente, 4, 0);   // sem o contorno preto ele some na boca
    lv_obj_set_style_border_color(s_dente, lv_color_hex(COR_FUNDO), 0);
    lv_obj_set_style_border_opa(s_dente, LV_OPA_COVER, 0);
    for (int i = 0; i < 3; i++) s_ponto[i] = bloco(s_rosto, 28, 28, 14);
    // Cada "z" nasce pequeno e o maior ja vai longe.
    static const lv_font_t *const letra[ZES] = {&lv_font_montserrat_16, &lv_font_montserrat_20, &lv_font_montserrat_28};
    for (int i = 0; i < ZES; i++) {
        s_z[i] = lv_label_create(s_rosto);
        lv_obj_set_style_text_font(s_z[i], letra[i], 0);
        lv_label_set_text(s_z[i], i == ZES - 1 ? "Z" : "z");
    }
    s_lua = bloco(s_rosto, 48, 48, 24);
    lv_obj_set_pos(s_lua, 96, 44);
    cor(s_lua, 0xffe2a0);
    s_lua_corte = bloco(s_rosto, 44, 44, 22);
    lv_obj_set_pos(s_lua_corte, 114, 36);
    cor(s_lua_corte, COR_FUNDO);

    // A bateria: discreta quando esta tudo bem, uma etiqueta vermelha quando nao.
    s_canto = caixa(tela, 480, 60);
    s_pilha_texto = lv_label_create(s_canto);
    lv_obj_set_style_text_font(s_pilha_texto, &lv_font_montserrat_28, 0);
    lv_label_set_text(s_pilha_texto, "");
    s_pilha = caixa(s_canto, 52, 28);
    lv_obj_set_style_border_width(s_pilha, 3, 0);
    lv_obj_set_style_radius(s_pilha, 8, 0);
    lv_obj_set_pos(s_pilha, 380, 22);
    s_pilha_cheia = bloco(s_pilha, 10, 16, 3);
    lv_obj_set_pos(s_pilha_cheia, 3, 3);
    s_pilha_bico = bloco(s_canto, 5, 12, 2);
    lv_obj_set_pos(s_pilha_bico, 434, 30);

    // Microfone aberto: quem esta na sala tem direito de saber.
    s_microfone = caixa(tela, 40, 30);
    static const int altura[3] = {12, 26, 18};
    for (int i = 0; i < 3; i++) {
        lv_obj_t *b = bloco(s_microfone, 6, altura[i], 3);
        cor(b, 0x9a7a2a);
        lv_obj_set_pos(b, i * 11, 15 - altura[i] / 2);
    }

    s_volume = bloco(tela, 300, 36, 18);
    lv_obj_set_pos(s_volume, 48, 408);
    cor(s_volume, 0x3a4858);
    s_volume_cheio = bloco(s_volume, 36, 36, 18);
    s_volume_texto = lv_label_create(tela);
    lv_obj_set_style_text_font(s_volume_texto, &lv_font_montserrat_28, 0);
    lv_obj_set_pos(s_volume_texto, 366, 411);

    s_texto = lv_label_create(tela);
    lv_obj_set_style_text_color(s_texto, lv_color_hex(COR_TEXTO), 0);
    lv_obj_set_style_text_font(s_texto, &lv_font_montserrat_28, 0);
    lv_obj_set_style_text_align(s_texto, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_width(s_texto, 420);
    lv_label_set_text(s_texto, "");
    ver(s_texto, false);

    s_debug = lv_label_create(tela);
    lv_obj_set_width(s_debug, 420);
    lv_label_set_long_mode(s_debug, LV_LABEL_LONG_MODE_CLIP);
    lv_obj_set_style_text_color(s_debug, lv_color_hex(0xffd84a), 0);
    lv_obj_set_style_text_font(s_debug, &lv_font_montserrat_16, 0);
    lv_label_set_text(s_debug, "");
    lv_obj_align(s_debug, LV_ALIGN_BOTTOM_MID, 0, -22);
}

static void brilho(int pct)
{
    if (pct == s_brilho) return;
    s_brilho = pct;
    tela_brilho(pct);
}

static uint32_t cor_do_estado(rosto_estado_t e)
{
    switch (e) {
    case ROSTO_OUVINDO: return 0xffc53d;    // ambar: sua vez
    case ROSTO_PENSANDO: return 0xb9a2ff;   // lilas
    case ROSTO_FALANDO: return 0x5cffb8;    // verde: vez dele
    case ROSTO_PARADO: return 0x5ce1ff;     // azul
    default: return 0x8fa0b4;               // cinza: sem conexao
    }
}

static void desenhar_bateria(uint32_t t, int x, int y)
{
    static int visto = -2;
    static bool visto_carga, visto_cabo;
    static uint32_t alerta_desde;
    int pct = s_bateria;
    bool carga = s_carregando, cabo = s_cabo, baixa = pct >= 0 && pct <= 15 && !cabo;

    lv_obj_set_pos(s_canto, x, y);
    // Pulsa ao cruzar 15, 10 e 5%, e depois fica quieta.
    int pulso = t - alerta_desde;
    lv_opa_t opaca = alerta_desde && pulso < S(2.4) && (pulso / S(0.4)) % 2 ? LV_OPA_40 : LV_OPA_COVER;
    if (lv_obj_get_style_opa(s_canto, 0) != opaca) lv_obj_set_style_opa(s_canto, opaca, 0);

    if (pct == visto && carga == visto_carga && cabo == visto_cabo) return;
    if (baixa && (visto > 15 || visto < 0 || visto_cabo || (visto > 10 && pct <= 10) || (visto > 5 && pct <= 5))) alerta_desde = t;
    visto = pct; visto_carga = carga; visto_cabo = cabo;

    ver(s_canto, pct >= 0);
    if (pct < 0) return;
    ver(s_pilha, !baixa);
    ver(s_pilha_bico, !baixa);
    lv_obj_set_style_bg_opa(s_pilha_texto, baixa ? LV_OPA_COVER : LV_OPA_TRANSP, 0);
    lv_label_set_text_fmt(s_pilha_texto, "%s%d%%", carga ? LV_SYMBOL_CHARGE " " : baixa ? LV_SYMBOL_BATTERY_EMPTY " " : "", pct);
    if (baixa) {
        lv_obj_set_style_bg_color(s_pilha_texto, lv_color_hex(COR_BAIXA), 0);
        lv_obj_set_style_text_color(s_pilha_texto, lv_color_hex(0), 0);
        lv_obj_set_style_radius(s_pilha_texto, 20, 0);
        lv_obj_set_style_pad_hor(s_pilha_texto, 20, 0);
        lv_obj_set_style_pad_ver(s_pilha_texto, 4, 0);
        lv_obj_align(s_pilha_texto, LV_ALIGN_TOP_RIGHT, -40, 14);
        return;
    }
    uint32_t c = cabo ? COR_CARGA : 0x7f90a0;
    lv_obj_set_style_border_color(s_pilha, lv_color_hex(c), 0);
    cor(s_pilha_cheia, c);
    cor(s_pilha_bico, c);
    lv_obj_set_width(s_pilha_cheia, 4 + 36 * pct / 100);
    lv_obj_set_style_text_color(s_pilha_texto, lv_color_hex(c), 0);
    lv_obj_set_style_pad_all(s_pilha_texto, 0, 0);
    lv_obj_align_to(s_pilha_texto, s_pilha, LV_ALIGN_OUT_LEFT_MID, -8, 0);
}

// Contra a marca no AMOLED: um pixel por vez, para ninguem ver o rosto pular.
static void passear(uint32_t t, bool quieto, int *x, int *y)
{
    static int alvo_x, alvo_y;
    if (t % S(60) == 0) {
        alvo_x = (int)(esp_random() % 17) - 8;
        alvo_y = (int)(esp_random() % 17) - 8;
    }
    if (!quieto || t % 10) return;
    *x += (alvo_x > *x) - (alvo_x < *x);
    *y += (alvo_y > *y) - (alvo_y < *y);
}

static void desenhar_boca(boca_t quer, uint32_t c_quer, float fase)
{
    // Trocar de boca: encolhe em dois quadros, troca, e cresce em tres.
    static const float encolhe[] = {0.5f, 0.15f}, cresce[] = {0.5f, 1.08f, 1};
    static boca_t boca = BOCA_RETA;
    static uint32_t c;
    static int passo = 3;    // negativo encolhendo; 0 a 2 crescendo; 3 pronta
    if (quer != boca && passo >= 0) passo = -2;
    if (quer == boca && passo < 0) passo = 0;
    if (passo >= 0) c = c_quer;
    float k = passo < 0 ? encolhe[passo + 2] : passo < 3 ? cresce[passo] : 1;
    if (passo < 3 && ++passo == 0) boca = quer;

    bool bloco_visivel = boca == BOCA_FALA || boca == BOCA_O || boca == BOCA_RETA || boca == BOCA_RONCO;
    ver(s_sorriso, boca == BOCA_SORRISO);
    ver(s_boca, bloco_visivel);
    for (int i = 0; i < 3; i++) ver(s_ponto[i], boca == BOCA_PONTOS);

    float w = 0, h = 0, topo = 0;
    switch (boca) {
    case BOCA_SORRISO: {
        // De canto: quase reto a esquerda, sobe so a direita.
        int sobe = (int)(72 * (k > 1 ? 1 : k));
        if (lv_arc_get_bg_angle_start(s_sorriso) != 112 - sobe) lv_arc_set_bg_angles(s_sorriso, 112 - sobe, 112);
        cor_arco(s_sorriso, c);
        lv_obj_set_pos(s_sorriso, 222 - 85, BOCA_Y - 150);
        break;
    }
    case BOCA_FALA:          // o topo fica parado: quem se mexe e o queixo
        w = 100 + 44 * s_som;
        h = 34 + 78 * s_som;
        topo = BOCA_Y - 32;
        break;
    case BOCA_O:
        w = h = 38;
        topo = BOCA_Y - 19;
        break;
    case BOCA_RONCO:         // abre ao puxar o ar, quase fecha ao soltar
        w = 26 + 12 * s_ar;
        h = 12 + 26 * s_ar;
        topo = BOCA_Y - h / 2;
        break;
    case BOCA_RETA:
        w = 60;
        h = 16;
        topo = BOCA_Y - 8;
        break;
    case BOCA_PONTOS:
        for (int i = 0; i < 3; i++) {
            float pulo = sinf(fase * 2 - i * 0.9f);
            cor(s_ponto[i], c);
            por(s_ponto[i], 240 + (i - 1) * 50 * k, BOCA_Y - (pulo > 0 ? 22 * pulo : 0), 28 * k, 28 * k);
        }
        break;
    }
    float dente = boca == BOCA_FALA ? (h * k - 38) * 0.8f : 0;
    if (dente > 32) dente = 32;
    ver(s_dente, dente >= 12);
    if (!bloco_visivel) return;
    cor(s_boca, c);
    por(s_boca, 240, topo + h / 2, w * k, h * k);
    if (dente >= 12) por(s_dente, 240 + w * 0.17f, topo + dente / 2, 34, dente);
}

static void quadro(lv_timer_t *timer)
{
    (void)timer;
    uint32_t t = ++s_quadro;
    rosto_estado_t e = s_estado;

    // Os pedidos chegam de outra tarefa como contadores; o prazo e marcado aqui.
    static uint32_t visto_alegre, visto_confuso, visto_volume, visto_toque;
    static uint32_t alegre_ate, confuso_ate, volume_ate, mexeu_em, pisca_em = S(3), olha_em = S(5), mudou_em;
    static rosto_estado_t visto_estado = ROSTO_FORA_DO_AR;
    static float olha_x, olha_y, fase, onda, silencio, pupila_x, pupila_y;
    static int anda_x, anda_y, toque;
    if (s_pedido_alegre != visto_alegre) { visto_alegre = s_pedido_alegre; alegre_ate = t + S(1.6); }
    if (s_pedido_confuso != visto_confuso) { visto_confuso = s_pedido_confuso; confuso_ate = t + S(1.8); mexeu_em = t; }
    if (s_pedido_volume != visto_volume) { visto_volume = s_pedido_volume; volume_ate = t + S(1.8); mexeu_em = t; }
    if (s_toque != visto_toque) { visto_toque = s_toque; toque = 4; mexeu_em = t; }
    if (e != visto_estado) { visto_estado = e; mudou_em = mexeu_em = t; }
    if (e == ROSTO_OUVINDO || e == ROSTO_PENSANDO || e == ROSTO_FALANDO) { mexeu_em = t; s_mexido = true; }
    if (toque || t < volume_ate) s_mexido = true;
    if (s_mexido) s_escuro = false;
    s_mexeu = mexeu_em;
    bool vivo = e != ROSTO_FORA_DO_AR;
    bool noite = s_noite;
    bool sono = e == ROSTO_PARADO && t - mexeu_em > (noite ? SONO_APOS_NOITE : SONO_APOS);
    static uint32_t dorme_desde;
    if (!sono) dorme_desde = t;
    s_sono = sono;
    // Ja adormecido, um terco dos quadros: o movimento e lento, e desenhar gasta.
    if (t - dorme_desde > S(3) && t % 3) return;
    s_ar = sono ? 0.5f - 0.5f * cosf(6.2832f * (t % RESPIRA) / RESPIRA) : 0;
    bool confuso = t < confuso_ate;
    bool alegre = t < alegre_ate && e == ROSTO_PARADO && !confuso;

    // Fases que voltam ao zero: sinf(t) perde a precisao depois de dias ligado.
    fase += 6.2832f / S(2.2);
    if (fase > 6.2832f * 2) fase -= 6.2832f * 2;
    onda += 6.2832f / S(1.2);
    if (onda > 6.2832f) onda -= 6.2832f;

    // O audio vem em blocos de 20 ms e o quadro dura 40: vale o maior dos dois.
    int nivel = s_pico > s_nivel ? s_pico : s_nivel;
    s_pico = 0;
    s_som += (nivel / 100.0f - s_som) * (nivel / 100.0f > s_som ? 0.8f : 0.55f);
    if (s_som < 0.01f) s_som = 0;
    silencio = s_som < 0.08f ? silencio + 1 : 0;

    // Piscar e olhar para os lados em intervalos irregulares: regular parece maquina.
    if (t > pisca_em + 2) pisca_em = esp_random() % 100 < 15 ? t + 6 : t + S(2) + esp_random() % S(4);
    if (pisca_em < mudou_em + 10) pisca_em = mudou_em + 10;
    bool piscando = t >= pisca_em && t <= pisca_em + 2 && vivo && !sono && !alegre;
    if (t > olha_em) {
        olha_em = t + S(2) + esp_random() % S(5);
        bool centro = esp_random() % 2;
        olha_x = centro ? 0 : (int)(esp_random() % 37) - 18;
        olha_y = centro ? 0 : (int)(esp_random() % 21) - 10;
    }

    forma_t olho = {OLHO_W, OLHO_H, 0, 0};
    float px = 0, py = 0;
    boca_t boca = BOCA_SORRISO;
    // Quanto a palpebra desce na ponta de fora e na de dentro, e quanto cada
    // sobrancelha sobe. A de dentro mais baixa e o que da a cara de mau.
    float fora = 12, dentro = 40, ergue[2] = {0, 0};
    switch (e) {
    case ROSTO_FORA_DO_AR:
        olho.h = 12;
        boca = BOCA_RETA;
        break;
    case ROSTO_PARADO:
        px = olha_x;
        py = olha_y;
        olho.y = 4 * sinf(fase);   // respira
        if (sono) { olho.h = 12; olho.y = 10 - 12 * s_ar; px = py = 0; boca = BOCA_RONCO; }
        break;
    case ROSTO_OUVINDO:
        olho.w = 108;
        olho.h = 138;
        fora = 2;
        dentro = 22;
        ergue[0] = 12;
        ergue[1] = 26;
        boca = BOCA_O;
        break;
    case ROSTO_PENSANDO:
        px = 14;
        py = -4;
        fora = 22;
        ergue[1] = 20;
        boca = BOCA_PONTOS;
        break;
    case ROSTO_FALANDO:
        olho.h = 114 + 10 * s_som;
        ergue[0] = 6 * s_som;
        ergue[1] = 14 * s_som;
        boca = silencio > S(0.6) ? BOCA_SORRISO : BOCA_FALA;
        break;
    }
    if (confuso) { boca = BOCA_RETA; fora = 18; dentro = 26; ergue[1] = 26; }
    if (alegre) { ergue[0] = 18; dentro = 28; }   // contente: uma piscadela, sem perder a pose
    if (sono || !vivo) fora = dentro = 0;

    // Dormindo os dois olhos sao um arco; na piscadela, so o direito. Sem rede
    // fica num traco: arco e "z" pareceriam um cochilo, e isso e um defeito.
    static float s_fora[2], s_dentro[2], s_ergue[2];
    uint32_t c = cor_do_estado(e);
    for (int i = 0; i < 2; i++) {
        forma_t alvo = olho;
        forma_t *f = &s_f_olho[i], *v = &s_v_olho[i];
        bool em_arco = (sono || (alegre && i)) && !confuso;
        if (em_arco) alvo.h = 12;
        bool arco_visivel = em_arco && f->h < 24;
        if (confuso) alvo.h = i ? 132 : 96;
        if (toque) { alvo.h *= 0.82f; alvo.w *= 1.08f; }
        if (piscando) {
            alvo.w += 10;
            ir(&f->h, 10, 0.75f);
            v->h = 0;
        } else {
            mola(&f->h, &v->h, alvo.h);
        }
        mola(&f->w, &v->w, alvo.w);
        ir(&f->x, 240 + (i ? OLHO_X : -OLHO_X) + px / 3, 0.35f);
        ir(&f->y, OLHO_Y + alvo.y + py / 3, 0.35f);

        ver(s_olho[i], !arco_visivel);
        ver(s_arco_olho[i], arco_visivel);
        if (arco_visivel) {
            cor_arco(s_arco_olho[i], c);
            int de = alegre ? 205 : 30, ate = alegre ? 335 : 150;
            if (lv_arc_get_bg_angle_start(s_arco_olho[i]) != de) lv_arc_set_bg_angles(s_arco_olho[i], de, ate);
            lv_obj_set_pos(s_arco_olho[i], (int)f->x - 56, (int)f->y + (alegre ? -32 : -84));
        } else {
            cor(s_olho[i], c);
            por(s_olho[i], f->x, f->y, f->w, f->h);
        }
        bool pupila = !arco_visivel && f->h > 64;
        ver(s_pupila[i], pupila);
        ver(s_brilho_olho[i], pupila);
        if (pupila) {
            float ph = 62 * (f->h / OLHO_H);
            por(s_pupila[i], f->x + pupila_x, f->y + 8 + pupila_y, 46, ph);
            por(s_brilho_olho[i], f->x + pupila_x - 8, f->y + 10 + pupila_y - ph * 0.2f, 14, 14);
        }

        ir(&s_fora[i], fora, 0.35f);
        ir(&s_dentro[i], dentro, 0.35f);
        ir(&s_ergue[i], ergue[i], 0.4f);
        float lado = i ? 1 : -1;   // para fora do rosto
        float x_fora = f->x + lado * (OLHO_W / 2 + 12), x_dentro = f->x - lado * (OLHO_W / 2 + 12);
        float k = f->h / OLHO_H, topo = f->y - f->h / 2;
        ver(s_palpebra[i], pupila);
        if (pupila) {
            riscar(s_palpebra[i], s_p_palpebra[i], x_fora, topo + s_fora[i] * k - PALPEBRA / 2,
                   x_dentro, topo + s_dentro[i] * k - PALPEBRA / 2);
        }
        // A sobrancelha nao desce com a piscada: so o olho fecha.
        float base = f->y - OLHO_H / 2 - 16 - s_ergue[i];
        float y1 = base + s_fora[i] - 4, y2 = base + s_dentro[i] - 4;
        ver(s_sobrancelha[i], vivo);
        lv_color_t cs = lv_color_hex(c);
        if (!lv_color_eq(lv_obj_get_style_line_color(s_sobrancelha[i], 0), cs)) lv_obj_set_style_line_color(s_sobrancelha[i], cs, 0);
        riscar(s_sobrancelha[i], s_p_sobrancelha[i], x_fora - lado * 6, y1, x_dentro + lado * 8, y2);
        if (i) {
            float cx = x_fora - 34, cy = y1 + (y2 - y1) * 0.25f;
            ver(s_corte, vivo);
            riscar(s_corte, s_p_corte, cx + 5, cy - 16, cx - 5, cy + 16);
        }
    }
    ir(&pupila_x, px, 0.45f);
    ir(&pupila_y, py, 0.45f);
    if (toque) toque--;

    desenhar_boca(boca, c, fase);

    // O microfone aberto: barras dos dois lados do rosto, nunca no lugar da
    // boca, que faria parecer que e ele quem fala. Em silencio, uma onda lenta.
    for (int i = 0; i < ORELHAS; i++) {
        bool dentro = i == 1 || i == 2;
        ver(s_orelha[i], e == ROSTO_OUVINDO);
        if (e != ROSTO_OUVINDO) continue;
        float h = (dentro ? 44 : 76) + 10 * sinf(onda + (dentro ? 1.6f : 0)) + (dentro ? 90 : 190) * s_som;
        static const int x[ORELHAS] = {30, 62, 418, 450};
        cor(s_orelha[i], c);
        por(s_orelha[i], x[i], OLHO_Y + 10, 16, h);
    }

    // Dormindo: os "z" saem um atras do outro, balancando, e somem no alto.
    for (int i = 0; i < ZES; i++) {
        ver(s_z[i], sono);
        if (!sono) continue;
        float k = ((t + (ZES - 1 - i) * RESPIRA / ZES) % RESPIRA) / (float)RESPIRA;
        lv_obj_set_style_text_color(s_z[i], lv_color_hex(c), 0);
        lv_obj_set_style_text_opa(s_z[i], (lv_opa_t)(255 * (k < 0.7f ? 1 : (1 - k) / 0.3f)), 0);
        lv_obj_set_pos(s_z[i], (int)(404 + 26 * k + 6 * sinf(k * 9)), (int)(OLHO_Y - 26 - 120 * k));
    }
    ver(s_lua, sono && noite);
    ver(s_lua_corte, sono && noite);

    ver(s_rosto, !s_com_aviso);   // com um aviso na tela, so o aviso
    passear(t, e == ROSTO_PARADO || !vivo, &anda_x, &anda_y);
    bool volume = t < volume_ate;
    static float sobe;       // abre lugar embaixo para o volume ou o debug
    ir(&sobe, s_debug_ligado || volume ? 26 : 0, 0.5f);
    lv_obj_set_pos(s_rosto, anda_x, anda_y - (int)sobe);
    ver(s_volume, volume);
    ver(s_volume_texto, volume);
    ver(s_debug, s_debug_ligado && !volume);
    if (volume) {
        static int visto = -1;
        int v = s_volume_visto;
        cor(s_volume_cheio, c);
        ver(s_volume_cheio, v > 0);
        lv_obj_set_width(s_volume_cheio, 36 + (300 - 36) * v / 100);
        if (v != visto) { visto = v; lv_label_set_text_fmt(s_volume_texto, "%d", v); }
        lv_obj_set_style_text_color(s_volume_texto, lv_color_hex(COR_TEXTO), 0);
    }
    desenhar_bateria(t, anda_x, anda_y);
    ver(s_microfone, s_escutando && !s_com_aviso);
    lv_obj_set_pos(s_microfone, 44 + anda_x, 21 + anda_y);

    // De noite ele acorda aos poucos: um clarao no escuro doi.
    static float claro = BRILHO_ATIVO;
    uint32_t parado = t - mexeu_em;
    float alvo = sono ? (noite ? BRILHO_SONO_NOITE : BRILHO_SONO)
               : parado > REPOUSO_APOS ? (noite ? BRILHO_REPOUSO_NOITE : BRILHO_REPOUSO)
               : noite ? BRILHO_ATIVO_NOITE : BRILHO_ATIVO;
    if (s_escuro) alvo = claro = 0;
    claro += alvo > claro ? (alvo - claro > 4 ? 4 : alvo - claro) : (alvo - claro < -2 ? -2 : alvo - claro);
    brilho((int)claro);
}

static void ao_pressionar(lv_event_t *evento)
{
    (void)evento;
    s_toque++;
    if (s_ao_toque) s_ao_toque();
}

void rosto_iniciar(void (*ao_toque)(void))
{
    s_ao_toque = ao_toque;
    tela_iniciar();
    tela_travar();
    montar();
    // Uma camada invisivel por cima de tudo: a tela inteira e o botao.
    lv_obj_t *botao = caixa(lv_screen_active(), 480, 480);
    lv_obj_set_clickable(botao, true);
    lv_obj_add_event_cb(botao, ao_pressionar, LV_EVENT_PRESSED, NULL);
    lv_timer_create(quadro, QUADRO_MS, NULL);
    tela_soltar();
}

void rosto_estado(rosto_estado_t estado) { s_nivel = s_pico = 0; s_estado = estado; }
void rosto_alegre(void) { s_pedido_alegre++; }
void rosto_confuso(void) { s_pedido_confuso++; }
void rosto_escutando(bool sim) { s_escutando = sim; }
uint32_t rosto_quadros(void) { return s_quadro; }
void rosto_noite(bool sim) { s_noite = sim; }
bool rosto_dormindo(void) { return s_sono; }
bool rosto_em_debug(void) { return s_debug_ligado; }
void rosto_escuro(void) { s_escuro = true; }
bool rosto_mexido(void) { return s_mexido; }

int rosto_parado_s(void)
{
    if (s_estado != ROSTO_PARADO && s_estado != ROSTO_FORA_DO_AR) return 0;
    return (int)((s_quadro - s_mexeu) * QUADRO_MS / 1000);
}

void rosto_apagar(void)
{
    tela_travar();   // sem soltar: ninguem mais desenha ate a placa apagar
    tela_apagar();
}

void rosto_nivel(int pct)
{
    s_nivel = pct < 0 ? 0 : pct > 100 ? 100 : pct;
    if (s_nivel > s_pico) s_pico = s_nivel;
}

void rosto_bateria(int pct, bool carregando, bool cabo)
{
    s_bateria = pct;
    s_carregando = carregando;
    s_cabo = cabo;
}

static char s_aviso[160];

static void mostrar(const char *texto)
{
    lv_label_set_text(s_texto, texto);
    lv_obj_center(s_texto);
    s_com_aviso = texto[0] != '\0';
    ver(s_texto, s_com_aviso);
}

void rosto_aviso(const char *formato, ...)
{
    va_list args;
    va_start(args, formato);
    tela_travar();
    vsnprintf(s_aviso, sizeof(s_aviso), formato, args);
    mostrar(s_aviso);
    tela_soltar();
    va_end(args);
}

static void sem_acento(char *s, bool uma_linha);

void rosto_por_cima(const char *texto)
{
    char limpo[200];
    if (texto) {
        snprintf(limpo, sizeof(limpo), "%s", texto);
        sem_acento(limpo, false);
    }
    tela_travar();
    mostrar(texto ? limpo : s_aviso);
    tela_soltar();
}

// A fonte da tela so tem ASCII: "amanhã" vira "amanha", e o resto vira "?".
static void sem_acento(char *s, bool uma_linha)
{
    static const char tabela[] = "AAAAAAACEEEEIIIIDNOOOOOxOUUUUYPsaaaaaaaceeeeiiiidnooooo/ouuuuypy";
    unsigned char *o = (unsigned char *)s;
    for (unsigned char *p = (unsigned char *)s; *p; p++) {
        if (*p == 0xC3 && p[1] >= 0x80 && p[1] < 0xC0) *o++ = tabela[*++p - 0x80];
        else if (*p >= 0xC0) *o++ = '?';
        else if (*p < 0x80) *o++ = *p == '\n' && uma_linha ? ' ' : *p;
    }
    *o = '\0';
}

static void linha_de_debug(bool viva, const char *formato, va_list args)
{
    char texto[200];
    vsnprintf(texto, sizeof(texto), formato, args);
    ESP_LOGI("debug", "%s", texto);
    sem_acento(texto, true);

    tela_travar();
    if (!s_ultima_viva) memmove(s_linhas[0], s_linhas[1], sizeof(s_linhas) - sizeof(s_linhas[0]));
    s_ultima_viva = viva;
    snprintf(s_linhas[DEBUG_LINHAS - 1], sizeof(s_linhas[0]), "%.*s", DEBUG_COLUNAS, texto);
    if (s_debug_ligado) lv_label_set_text_fmt(s_debug, "%s\n%s\n%s", s_linhas[0], s_linhas[1], s_linhas[2]);
    tela_soltar();
}

void rosto_depurar(const char *formato, ...)
{
    va_list args;
    va_start(args, formato);
    linha_de_debug(false, formato, args);
    va_end(args);
}

void rosto_depurar_vivo(const char *formato, ...)
{
    va_list args;
    va_start(args, formato);
    linha_de_debug(true, formato, args);
    va_end(args);
}

void rosto_debug_alternar(void)
{
    tela_travar();
    s_debug_ligado = !s_debug_ligado;
    if (s_debug_ligado) lv_label_set_text_fmt(s_debug, "%s\n%s\n%s", s_linhas[0], s_linhas[1], s_linhas[2]);
    tela_soltar();
}

void rosto_volume(int volume)
{
    s_volume_visto = volume;
    s_pedido_volume++;
}
