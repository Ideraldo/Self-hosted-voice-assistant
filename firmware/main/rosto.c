#include "rosto.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "bsp/esp-bsp.h"
#include "esp_log.h"
#include "esp_random.h"
#include "lvgl.h"

#define U 15                       // pixels por unidade da grade
#define Y0 ((480 - 25 * U) / 2)    // a grade tem 25 de altura: sobra em cima e embaixo
#define QUADRO_MS 100

#define COR_FUNDO   0x05070c
#define COR_CORPO   0x38e0ff
#define COR_SOMBRA  0x1fb3d1
#define COR_BRILHO  0xa9f3ff
#define COR_VISOR   0x071018
#define COR_OLHO    0xeafcff
#define COR_ACESO   0xffd84a
#define COR_ROSA    0xff8fb0
#define COR_APAGADO 0x6b7c90

// Brilho: cheio enquanto conversa, baixo em repouso. AMOLED marca com imagem
// parada e forte; em repouso o rosto tambem anda alguns pixels (ver `passear`).
#define BRILHO_ATIVO 90
#define BRILHO_REPOUSO 35
#define REPOUSO_APOS (30 * 1000 / QUADRO_MS)

static void (*s_ao_toque)(void);
static volatile rosto_estado_t s_estado = ROSTO_FORA_DO_AR;
static volatile uint32_t s_alegre_ate, s_confuso_ate, s_pedido_alegre, s_pedido_confuso;
static uint32_t s_quadro, s_parado_desde;
static int s_brilho = -1;

static lv_obj_t *s_bicho, *s_olhar, *s_texto;
static lv_obj_t *s_corpo[8], *s_sombra[2], *s_lampada[2], *s_onda[6];
static lv_obj_t *s_normal[2], *s_feliz[2][3], *s_fechado[2];
static lv_obj_t *s_bochecha[2], *s_sorriso[3], *s_boca_o, *s_boca_aberta, *s_ponto[3];
static int s_n_corpo;

static lv_obj_t *s_barra[10];
static volatile int s_volume_visto;
static volatile uint32_t s_pedido_volume;

#define DEBUG_LINHAS 3
#define DEBUG_COLUNAS 40
static lv_obj_t *s_debug;
static volatile bool s_debug_ligado = true;
static char s_linhas[DEBUG_LINHAS][DEBUG_COLUNAS + 1];
static bool s_ultima_viva;

static lv_obj_t *caixa(lv_obj_t *pai)
{
    lv_obj_t *o = lv_obj_create(pai);
    lv_obj_remove_style_all(o);
    lv_obj_set_size(o, 480, 480);
    lv_obj_set_pos(o, 0, 0);
    lv_obj_set_clickable(o, false);
    lv_obj_set_scrollable(o, false);
    return o;
}

static lv_obj_t *ret(lv_obj_t *pai, int x, int y, int w, int h, uint32_t cor)
{
    lv_obj_t *o = lv_obj_create(pai);
    lv_obj_remove_style_all(o);
    lv_obj_set_pos(o, x * U, Y0 + y * U);
    lv_obj_set_size(o, w * U, h * U);
    lv_obj_set_style_bg_color(o, lv_color_hex(cor), 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    lv_obj_set_clickable(o, false);
    lv_obj_set_scrollable(o, false);
    return o;
}

static void ver(lv_obj_t *o, bool visivel)
{
    lv_obj_set_hidden(o, !visivel);
}

static void cor(lv_obj_t *o, uint32_t c)
{
    lv_obj_set_style_bg_color(o, lv_color_hex(c), 0);
}

static lv_obj_t *corpo(lv_obj_t *pai, int x, int y, int w, int h)
{
    return s_corpo[s_n_corpo++] = ret(pai, x, y, w, h, COR_CORPO);
}

static void montar(void)
{
    lv_obj_t *tela = lv_screen_active();
    lv_obj_set_style_bg_color(tela, lv_color_hex(COR_FUNDO), 0);
    lv_obj_set_style_bg_opa(tela, LV_OPA_COVER, 0);
    lv_obj_set_scrollable(tela, false);

    s_bicho = caixa(tela);

    // antena e as ondas que acendem quando ele ouve
    corpo(s_bicho, 15, 3, 2, 3);
    s_lampada[0] = ret(s_bicho, 15, 0, 2, 3, COR_CORPO);
    s_lampada[1] = ret(s_bicho, 14, 1, 4, 1, COR_CORPO);
    static const int ondas[6][3] = {{12, 0, 3}, {19, 0, 3}, {10, 0, 4}, {21, 0, 4}, {8, 0, 5}, {23, 0, 5}};
    for (int i = 0; i < 6; i++) s_onda[i] = ret(s_bicho, ondas[i][0], ondas[i][1], 1, ondas[i][2], COR_ACESO);

    // corpo: tres retangulos dao o canto arredondado em dois degraus
    corpo(s_bicho, 9, 6, 14, 16);
    corpo(s_bicho, 8, 7, 16, 14);
    corpo(s_bicho, 7, 8, 18, 12);
    ret(s_bicho, 10, 7, 5, 1, COR_BRILHO);
    s_sombra[0] = ret(s_bicho, 9, 21, 14, 1, COR_SOMBRA);
    s_sombra[1] = ret(s_bicho, 8, 20, 16, 1, COR_SOMBRA);
    corpo(s_bicho, 11, 22, 3, 2);  // pes
    corpo(s_bicho, 18, 22, 3, 2);

    // o visor
    ret(s_bicho, 10, 9, 12, 10, COR_VISOR);
    ret(s_bicho, 9, 10, 14, 8, COR_VISOR);

    // olhos: o normal, o alegre (arco) e o fechado ocupam o mesmo lugar
    s_olhar = caixa(s_bicho);
    for (int i = 0; i < 2; i++) {
        int x = i == 0 ? 11 : 18;
        s_normal[i] = ret(s_olhar, x, 11, 3, 4, COR_OLHO);
        s_feliz[i][0] = ret(s_olhar, x, 13, 1, 1, COR_OLHO);
        s_feliz[i][1] = ret(s_olhar, x + 1, 12, 1, 1, COR_OLHO);
        s_feliz[i][2] = ret(s_olhar, x + 2, 13, 1, 1, COR_OLHO);
        s_fechado[i] = ret(s_olhar, x, 13, 3, 1, COR_OLHO);
    }

    s_bochecha[0] = ret(s_bicho, 10, 16, 2, 1, COR_ROSA);
    s_bochecha[1] = ret(s_bicho, 20, 16, 2, 1, COR_ROSA);

    // boca: uma peca por estado, no mesmo lugar
    s_sorriso[0] = ret(s_bicho, 14, 16, 1, 1, COR_OLHO);
    s_sorriso[1] = ret(s_bicho, 15, 17, 2, 1, COR_OLHO);
    s_sorriso[2] = ret(s_bicho, 17, 16, 1, 1, COR_OLHO);
    s_boca_o = ret(s_bicho, 15, 16, 2, 2, COR_OLHO);
    s_boca_aberta = ret(s_bicho, 14, 15, 4, 3, COR_OLHO);
    s_ponto[0] = ret(s_bicho, 13, 16, 1, 1, COR_OLHO);
    s_ponto[1] = ret(s_bicho, 16, 16, 1, 1, COR_OLHO);
    s_ponto[2] = ret(s_bicho, 19, 16, 1, 1, COR_OLHO);

    s_texto = lv_label_create(tela);
    lv_obj_set_style_text_color(s_texto, lv_color_hex(COR_OLHO), 0);
    lv_obj_set_style_text_font(s_texto, &lv_font_montserrat_20, 0);
    lv_obj_set_style_text_align(s_texto, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_bg_color(s_texto, lv_color_hex(COR_FUNDO), 0);
    lv_obj_set_style_bg_opa(s_texto, LV_OPA_COVER, 0);
    lv_obj_set_style_pad_all(s_texto, 14, 0);
    lv_label_set_text(s_texto, "");
    lv_obj_center(s_texto);
    ver(s_texto, false);

    s_debug = lv_label_create(tela);
    lv_obj_set_width(s_debug, 430);
    lv_label_set_long_mode(s_debug, LV_LABEL_LONG_MODE_CLIP);
    lv_obj_set_style_text_color(s_debug, lv_color_hex(COR_ACESO), 0);
    lv_obj_set_style_text_font(s_debug, &lv_font_montserrat_20, 0);
    lv_obj_set_style_text_align(s_debug, LV_TEXT_ALIGN_CENTER, 0);
    lv_label_set_text(s_debug, "");
    lv_obj_align(s_debug, LV_ALIGN_BOTTOM_MID, 0, -8);

    for (int i = 0; i < 10; i++) {
        s_barra[i] = ret(tela, 0, 0, 1, 1, COR_CORPO);
        lv_obj_set_size(s_barra[i], 28, 34);
        lv_obj_set_pos(s_barra[i], 60 + i * 36, 420);
        ver(s_barra[i], false);
    }
}

typedef enum { OLHO_NORMAL, OLHO_FELIZ, OLHO_FECHADO } olho_t;
typedef enum { BOCA_SORRISO, BOCA_O, BOCA_ABERTA, BOCA_PONTOS, BOCA_NENHUMA } boca_t;

static void olho(int i, olho_t tipo, uint32_t c)
{
    ver(s_normal[i], tipo == OLHO_NORMAL);
    ver(s_fechado[i], tipo == OLHO_FECHADO);
    cor(s_normal[i], c);
    for (int k = 0; k < 3; k++) ver(s_feliz[i][k], tipo == OLHO_FELIZ);
}

static void boca(boca_t tipo, int pontos)
{
    for (int k = 0; k < 3; k++) ver(s_sorriso[k], tipo == BOCA_SORRISO);
    ver(s_boca_o, tipo == BOCA_O);
    ver(s_boca_aberta, tipo == BOCA_ABERTA);
    for (int k = 0; k < 3; k++) ver(s_ponto[k], tipo == BOCA_PONTOS && k < pontos);
}

static void brilho(int pct)
{
    if (pct == s_brilho) return;
    s_brilho = pct;
    bsp_display_brightness_set(pct);
}

static void quadro(lv_timer_t *timer)
{
    (void)timer;
    uint32_t t = ++s_quadro;
    rosto_estado_t e = s_estado;

    // Os pedidos chegam de outra tarefa como contadores; o prazo e marcado aqui.
    static uint32_t visto_alegre, visto_confuso;
    if (s_pedido_alegre != visto_alegre) { visto_alegre = s_pedido_alegre; s_alegre_ate = t + 14; }
    if (s_pedido_confuso != visto_confuso) { visto_confuso = s_pedido_confuso; s_confuso_ate = t + 16; }
    bool alegre = t < s_alegre_ate, confuso = t < s_confuso_ate;

    bool vivo = e != ROSTO_FORA_DO_AR;
    uint32_t c_corpo = vivo ? COR_CORPO : COR_APAGADO;
    for (int i = 0; i < s_n_corpo; i++) cor(s_corpo[i], c_corpo);
    for (int i = 0; i < 2; i++) cor(s_sombra[i], vivo ? COR_SOMBRA : 0x4d5a6b);

    bool ouvindo = e == ROSTO_OUVINDO;
    for (int i = 0; i < 2; i++) cor(s_lampada[i], ouvindo ? COR_ACESO : c_corpo);
    int fase = (t / 3) % 4;  // as ondas acendem de dentro para fora
    for (int i = 0; i < 6; i++) ver(s_onda[i], ouvindo && fase > i / 2);

    // Piscar: dois quadros a cada quatro segundos e pouco, fora de fase.
    bool piscando = (t % 43) < 2;
    olho_t tipo = OLHO_NORMAL;
    uint32_t c_olho = ouvindo ? COR_ACESO : COR_OLHO;
    int olhar_x = 0, olhar_y = 0;
    boca_t b = BOCA_SORRISO;
    int pontos = 0;

    switch (e) {
    case ROSTO_FORA_DO_AR:
        tipo = OLHO_FECHADO;
        b = BOCA_NENHUMA;
        break;
    case ROSTO_PARADO:
        tipo = alegre ? OLHO_FELIZ : (piscando ? OLHO_FECHADO : OLHO_NORMAL);
        break;
    case ROSTO_OUVINDO:
        b = BOCA_O;
        break;
    case ROSTO_PENSANDO:
        // Olha para cima e para o lado, e conta reticencias na boca.
        olhar_x = U;
        olhar_y = -U;
        b = BOCA_PONTOS;
        pontos = 1 + (t / 4) % 3;
        break;
    case ROSTO_FALANDO: {
        static const boca_t ciclo[] = {BOCA_ABERTA, BOCA_O, BOCA_ABERTA, BOCA_SORRISO};
        b = ciclo[(t / 2) % 4];
        tipo = piscando ? OLHO_FECHADO : OLHO_NORMAL;
        break;
    }
    }

    olho(0, tipo, c_olho);
    olho(1, confuso && vivo ? OLHO_FECHADO : tipo, c_olho);
    if (confuso && vivo) b = BOCA_O;
    boca(b, pontos);
    for (int i = 0; i < 2; i++) ver(s_bochecha[i], vivo && !confuso);
    lv_obj_set_pos(s_olhar, olhar_x, olhar_y);

    // Em repouso ele respira (sobe e desce um pouco) e, a cada minuto, muda
    // alguns pixels de lugar: e o que evita a marca na tela AMOLED.
    static int passeio_x, passeio_y;
    if (e != ROSTO_PARADO) s_parado_desde = t;
    if (t % (60 * 1000 / QUADRO_MS) == 0) {
        passeio_x = (int)(esp_random() % 13) - 6;
        passeio_y = (int)(esp_random() % 13) - 6;
    }
    int respiro = (e == ROSTO_PARADO && (t / 12) % 2) ? 3 : 0;
    // Com o debug ligado ele sobe, para o texto caber embaixo dos pes.
    int subida = s_debug_ligado ? 38 : 0;
    lv_obj_set_pos(s_bicho, passeio_x, passeio_y + respiro - subida);

    static uint32_t visto_volume, volume_ate;
    if (s_pedido_volume != visto_volume) { visto_volume = s_pedido_volume; volume_ate = t + 18; s_parado_desde = t; }
    bool barra = t < volume_ate;
    for (int i = 0; i < 10; i++) {
        ver(s_barra[i], barra);
        cor(s_barra[i], i < s_volume_visto / 10 ? COR_CORPO : 0x1c2a38);
    }
    ver(s_debug, s_debug_ligado && !barra);

    brilho(t - s_parado_desde > REPOUSO_APOS ? BRILHO_REPOUSO : BRILHO_ATIVO);
}

static void ao_pressionar(lv_event_t *evento)
{
    (void)evento;
    if (s_ao_toque) s_ao_toque();
}

void rosto_iniciar(void (*ao_toque)(void))
{
    s_ao_toque = ao_toque;
    bsp_display_start();
    bsp_display_lock(0);
    montar();
    // Uma camada invisivel por cima de tudo: a tela inteira e o botao.
    lv_obj_t *botao = caixa(lv_screen_active());
    lv_obj_set_clickable(botao, true);
    lv_obj_add_event_cb(botao, ao_pressionar, LV_EVENT_PRESSED, NULL);
    lv_timer_create(quadro, QUADRO_MS, NULL);
    bsp_display_unlock();
}

void rosto_estado(rosto_estado_t estado) { s_estado = estado; }
void rosto_alegre(void) { s_pedido_alegre++; }
void rosto_confuso(void) { s_pedido_confuso++; }

void rosto_aviso(const char *formato, ...)
{
    char texto[160];
    va_list args;
    va_start(args, formato);
    vsnprintf(texto, sizeof(texto), formato, args);
    va_end(args);

    bsp_display_lock(0);
    lv_label_set_text(s_texto, texto);
    lv_obj_center(s_texto);
    ver(s_texto, texto[0] != '\0');
    bsp_display_unlock();
}

// A fonte da tela so tem ASCII: "amanhã" vira "amanha", e o resto vira "?".
static void sem_acento(char *s)
{
    static const char tabela[] = "AAAAAAACEEEEIIIIDNOOOOOxOUUUUYPsaaaaaaaceeeeiiiidnooooo/ouuuuypy";
    unsigned char *o = (unsigned char *)s;
    for (unsigned char *p = (unsigned char *)s; *p; p++) {
        if (*p == 0xC3 && p[1] >= 0x80 && p[1] < 0xC0) *o++ = tabela[*++p - 0x80];
        else if (*p >= 0xC0) *o++ = '?';
        else if (*p < 0x80) *o++ = *p == '\n' ? ' ' : *p;
    }
    *o = '\0';
}

static void linha_de_debug(bool viva, const char *formato, va_list args)
{
    char texto[200];
    vsnprintf(texto, sizeof(texto), formato, args);
    ESP_LOGI("debug", "%s", texto);
    sem_acento(texto);

    bsp_display_lock(0);
    if (!s_ultima_viva) memmove(s_linhas[0], s_linhas[1], sizeof(s_linhas) - sizeof(s_linhas[0]));
    s_ultima_viva = viva;
    snprintf(s_linhas[DEBUG_LINHAS - 1], sizeof(s_linhas[0]), "%.*s", DEBUG_COLUNAS, texto);
    if (s_debug_ligado) lv_label_set_text_fmt(s_debug, "%s\n%s\n%s", s_linhas[0], s_linhas[1], s_linhas[2]);
    bsp_display_unlock();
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
    bsp_display_lock(0);
    s_debug_ligado = !s_debug_ligado;
    if (s_debug_ligado) lv_label_set_text_fmt(s_debug, "%s\n%s\n%s", s_linhas[0], s_linhas[1], s_linhas[2]);
    bsp_display_unlock();
}

void rosto_volume(int volume)
{
    s_volume_visto = volume;
    s_pedido_volume++;
}
