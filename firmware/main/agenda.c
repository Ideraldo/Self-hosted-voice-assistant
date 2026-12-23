#include "agenda.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#define ATRASO_MAXIMO 600
#define VERSAO 1

static void juntar(char *s, size_t tam, const char *formato, ...)
{
    size_t n = strlen(s);
    if (n + 1 >= tam) return;
    va_list args;
    va_start(args, formato);
    vsnprintf(s + n, tam - n, formato, args);
    va_end(args);
}

static struct tm local(int64_t t)
{
    time_t x = (time_t)t;
    struct tm r;
    localtime_r(&x, &r);
    return r;
}

static int64_t montar(struct tm dia, int dias, int hora, int minuto)
{
    dia.tm_mday += dias;
    dia.tm_hour = hora;
    dia.tm_min = minuto;
    dia.tm_sec = 0;
    dia.tm_isdst = -1;
    return mktime(&dia);
}

// "a uma", "as duas", "as vinte e uma": hora e feminina, e a voz le "1" como "um".
static void falar_hora(char *s, size_t tam, int h, int m)
{
    if (h == 0) juntar(s, tam, "à meia-noite");
    else if (h == 12) juntar(s, tam, "ao meio-dia");
    else if (h == 1) juntar(s, tam, "à uma");
    else if (h == 2) juntar(s, tam, "às duas");
    else if (h == 21) juntar(s, tam, "às vinte e uma");
    else if (h == 22) juntar(s, tam, "às vinte e duas");
    else juntar(s, tam, "às %d", h);
    if (m == 30) juntar(s, tam, " e meia");
    else if (m) juntar(s, tam, " e %d", m);
    else if (h != 0 && h != 12) juntar(s, tam, h == 1 ? " hora" : " horas");
}

static void falar_duracao(char *s, size_t tam, int seg)
{
    int h = seg / 3600, m = seg % 3600 / 60, x = seg % 60;
    if (h >= 1) x = 0;   // "2 horas, 3 minutos e 7 segundos" ninguem fala
    if (h == 1) juntar(s, tam, "uma hora");
    else if (h == 2) juntar(s, tam, "duas horas");
    else if (h) juntar(s, tam, "%d horas", h);
    if (m) juntar(s, tam, "%s%d minuto%s", h ? " e " : "", m, m > 1 ? "s" : "");
    if (x) juntar(s, tam, "%s%d segundo%s", h || m ? " e " : "", x, x > 1 ? "s" : "");
    if (!h && !m && !x) juntar(s, tam, "menos de um segundo");
}

static const char *const DIAS[7] = {"domingo", "segunda", "terça", "quarta", "quinta", "sexta", "sábado"};

static void falar_dia(char *s, size_t tam, int64_t agora, int64_t quando)
{
    struct tm h = local(agora), q = local(quando);
    int dias = (int)((montar(q, 0, 12, 0) - montar(h, 0, 12, 0) + 43200) / 86400);
    if (dias == 0) juntar(s, tam, "hoje ");
    else if (dias == 1) juntar(s, tam, "amanhã ");
    else juntar(s, tam, "%s ", DIAS[q.tm_wday]);
}

static void falar_quando(char *s, size_t tam, int64_t agora, const agenda_item_t *i)
{
    if (i->repetir == AG_TODO_DIA) juntar(s, tam, "todo dia ");
    else if (i->repetir == AG_DIAS_UTEIS) juntar(s, tam, "de segunda a sexta, ");
    else falar_dia(s, tam, agora, i->quando);
    falar_hora(s, tam, i->hora, i->minuto);
}

static void descrever(char *s, size_t tam, int64_t agora, const agenda_item_t *i)
{
    if (i->tipo == AG_TIMER) {
        juntar(s, tam, "timer de ");
        falar_duracao(s, tam, i->duracao);
        juntar(s, tam, ", faltam ");
        int falta = i->quando > agora ? (int)(i->quando - agora) : 0;
        falar_duracao(s, tam, falta >= 60 ? (falta + 30) / 60 * 60 : falta);
        return;
    }
    if (i->tipo == AG_ALARME) juntar(s, tam, "alarme ");
    else juntar(s, tam, "lembrete de %s, ", i->texto);
    falar_quando(s, tam, agora, i);
}

static agenda_item_t *novo(agenda_t *a, char *frase, size_t tam)
{
    frase[0] = '\0';
    a->versao = VERSAO;
    if (a->n >= AGENDA_MAX) {
        juntar(frase, tam, "Já tenho coisa demais marcada. Cancela alguma primeiro.");
        return NULL;
    }
    agenda_item_t *i = &a->itens[a->n];
    memset(i, 0, sizeof(*i));
    return i;
}

static void copiar(char *para, const char *de)
{
    size_t n = strlen(de);
    if (n >= AGENDA_TEXTO) {
        n = AGENDA_TEXTO - 1;
        while (n && ((unsigned char)de[n] & 0xC0) == 0x80) n--;   // nao parte uma letra acentuada
    }
    memcpy(para, de, n);
    para[n] = '\0';
}

bool agenda_timer(agenda_t *a, int64_t agora, int segundos, char *frase, size_t tam)
{
    agenda_item_t *i = novo(a, frase, tam);
    if (!i) return false;
    if (segundos < 1 || segundos > 7 * 86400) {
        juntar(frase, tam, "Não entendi por quanto tempo.");
        return false;
    }
    *i = (agenda_item_t){.quando = agora + segundos, .duracao = segundos, .tipo = AG_TIMER};
    a->n++;
    juntar(frase, tam, "Timer de ");
    falar_duracao(frase, tam, segundos);
    juntar(frase, tam, ".");
    return true;
}

static bool dia_util(int64_t t)
{
    int d = local(t).tm_wday;
    return d != 0 && d != 6;
}

static int64_t proxima(int64_t depois_de, int hora, int minuto, int repetir)
{
    struct tm d = local(depois_de);
    for (int k = 0;; k++) {
        int64_t t = montar(d, k, hora, minuto);
        if (t > depois_de && (repetir != AG_DIAS_UTEIS || dia_util(t))) return t;
    }
}

bool agenda_marcar(agenda_t *a, int64_t agora, agenda_tipo_t tipo, int hora, int minuto, int dia,
                   agenda_repetir_t repetir, const char *texto, char *frase, size_t tam)
{
    agenda_item_t *i = novo(a, frase, tam);
    if (!i) return false;
    if (hora < 0 || hora > 23 || minuto < 0 || minuto > 59 || repetir > AG_DIAS_UTEIS) {
        juntar(frase, tam, "Não entendi o horário.");
        return false;
    }
    struct tm h = local(agora);
    int64_t quando;
    if (dia == AG_SEM_DIA || repetir != AG_UMA_VEZ) quando = proxima(agora, hora, minuto, repetir);
    else if (dia == AG_HOJE) quando = montar(h, 0, hora, minuto);
    else if (dia == AG_AMANHA) quando = montar(h, 1, hora, minuto);
    else {
        quando = montar(h, (dia - h.tm_wday + 7) % 7, hora, minuto);
        if (quando <= agora) quando = montar(h, 7, hora, minuto);
    }
    if (quando <= agora) {
        juntar(frase, tam, "Esse horário já passou hoje.");
        return false;
    }
    i->quando = quando;
    i->tipo = tipo;
    i->repetir = repetir;
    i->hora = hora;
    i->minuto = minuto;
    if (texto) copiar(i->texto, texto);
    a->n++;
    if (tipo == AG_ALARME) juntar(frase, tam, repetir == AG_DIAS_UTEIS ? "Alarme marcado, " : "Alarme marcado pra ");
    else juntar(frase, tam, "Beleza, te lembro de %s ", i->texto);
    falar_quando(frase, tam, agora, i);
    juntar(frase, tam, ".");
    return true;
}

bool agenda_lembrar_em(agenda_t *a, int64_t agora, int segundos, const char *texto, char *frase, size_t tam)
{
    agenda_item_t *i = novo(a, frase, tam);
    if (!i) return false;
    if (segundos < 1 || segundos > 30 * 86400) {
        juntar(frase, tam, "Não entendi quando.");
        return false;
    }
    struct tm q = local(agora + segundos);
    *i = (agenda_item_t){.quando = agora + segundos, .tipo = AG_LEMBRETE, .hora = q.tm_hour, .minuto = q.tm_min};
    copiar(i->texto, texto);
    a->n++;
    juntar(frase, tam, "Beleza, daqui a ");
    falar_duracao(frase, tam, segundos);
    juntar(frase, tam, " te lembro de %s.", i->texto);
    return true;
}

// Os indices em ordem de vencimento.
static int em_ordem(const agenda_t *a, int *ordem)
{
    for (int i = 0; i < a->n; i++) {
        int k = i;
        while (k > 0 && a->itens[ordem[k - 1]].quando > a->itens[i].quando) { ordem[k] = ordem[k - 1]; k--; }
        ordem[k] = i;
    }
    return a->n;
}

#define FALADOS 5

static void enumerar(const agenda_t *a, int64_t agora, const int *quais, int n, char *frase, size_t tam)
{
    for (int k = 0; k < n && k < FALADOS; k++) {
        if (k) juntar(frase, tam, "; ");
        descrever(frase, tam, agora, &a->itens[quais[k]]);
    }
    if (n > FALADOS) juntar(frase, tam, "; e mais %d", n - FALADOS);
    juntar(frase, tam, ".");
}

void agenda_listar(const agenda_t *a, int64_t agora, char *frase, size_t tam)
{
    int ordem[AGENDA_MAX];
    int n = em_ordem(a, ordem);
    frase[0] = '\0';
    if (!n) { juntar(frase, tam, "Não tem nada marcado."); return; }
    juntar(frase, tam, "Tem ");
    enumerar(a, agora, ordem, n, frase, tam);
}

static void tirar(agenda_t *a, int i)
{
    memmove(&a->itens[i], &a->itens[i + 1], (a->n - i - 1) * sizeof(a->itens[0]));
    a->n--;
}

// Sem acento e em minusculas, para "remédio" achar "remedio".
static void simples(const char *de, char *para, size_t tam)
{
    static const char tabela[] = "aaaaaaaceeeeiiiidnooooo/ouuuuypy";
    size_t n = 0;
    for (const unsigned char *p = (const unsigned char *)de; *p && n + 1 < tam; p++) {
        if (*p == 0xC3 && p[1] >= 0x80 && p[1] < 0xC0) para[n++] = tabela[(*++p - 0x80) & 31];
        else para[n++] = *p >= 'A' && *p <= 'Z' ? *p + 32 : *p;
    }
    para[n] = '\0';
}

bool agenda_cancelar(agenda_t *a, int64_t agora, int tipo, int hora, int minuto, const char *texto,
                     bool todos, char *frase, size_t tam)
{
    int ordem[AGENDA_MAX], quais[AGENDA_MAX], n = 0;
    char busca[AGENDA_TEXTO] = "", nome[AGENDA_TEXTO];
    if (texto) simples(texto, busca, sizeof(busca));
    em_ordem(a, ordem);
    for (int k = 0; k < a->n; k++) {
        const agenda_item_t *i = &a->itens[ordem[k]];
        if (tipo && i->tipo != tipo) continue;
        // "o das sete" pode ser o das dezenove.
        if (hora >= 0 && (i->tipo == AG_TIMER || i->hora % 12 != hora % 12 || (hora > 12 && i->hora != hora))) continue;
        if (hora >= 0 && minuto > 0 && i->minuto != minuto) continue;
        if (busca[0]) {
            simples(i->texto, nome, sizeof(nome));
            if (!strstr(nome, busca)) continue;
        }
        quais[n++] = ordem[k];
    }
    frase[0] = '\0';
    if (!n) {
        juntar(frase, tam, a->n ? "Não achei esse. " : "Não tem nada marcado.");
        if (a->n) { juntar(frase, tam, "Tem "); enumerar(a, agora, ordem, a->n, frase, tam); }
        return false;
    }
    if (n > 1 && !todos) {
        juntar(frase, tam, "Tem ");
        enumerar(a, agora, quais, n, frase, tam);
        juntar(frase, tam, " Qual eu cancelo?");
        return true;
    }
    if (n == 1) {
        juntar(frase, tam, "Cancelei: ");
        enumerar(a, agora, quais, 1, frase, tam);
    } else {
        juntar(frase, tam, "Cancelei os %d.", n);
    }
    // Do maior indice para o menor: tirar um nao move os que faltam.
    for (int i = a->n - 1; i >= 0; i--) {
        for (int k = 0; k < n; k++) if (quais[k] == i) { tirar(a, i); break; }
    }
    return false;
}

bool agenda_vencido(agenda_t *a, int64_t agora, agenda_item_t *item)
{
    for (int i = 0; i < a->n;) {
        agenda_item_t *x = &a->itens[i];
        if (x->quando > agora) { i++; continue; }
        *item = *x;
        bool velho = x->tipo != AG_LEMBRETE && agora - x->quando > ATRASO_MAXIMO;
        if (x->repetir) x->quando = proxima(agora, x->hora, x->minuto, x->repetir);
        else tirar(a, i);
        if (!velho) return true;
    }
    return false;
}

bool agenda_valida(const agenda_t *a)
{
    if (a->versao != VERSAO || a->n < 0 || a->n > AGENDA_MAX) return false;
    for (int i = 0; i < a->n; i++) {
        const agenda_item_t *x = &a->itens[i];
        if (x->tipo < AG_TIMER || x->tipo > AG_LEMBRETE || x->repetir > AG_DIAS_UTEIS || x->hora > 23
            || x->minuto > 59 || !memchr(x->texto, 0, AGENDA_TEXTO)) return false;
    }
    return true;
}
