#include "sono.h"

bool sono_noite(int hora) { return hora >= 23 || hora < 7; }

bool sono_hora(bool cabo, bool noite, bool quieto, int parado_s)
{
    if (cabo) return false;
    return parado_s >= (quieto ? SONO_PARADO_QUIETO_S : noite ? SONO_PARADO_NOITE_S : SONO_PARADO_DIA_S);
}

bool sono_cabe(int64_t agora, int64_t proximo)
{
    return proximo == 0 || proximo - agora > SONO_ALARME_PERTO_S;
}

int64_t sono_despertar(int64_t agora, int64_t proximo)
{
    return proximo ? agora + (proximo - agora) * 9 / 10 - 120 : 0;
}

int64_t sono_cochilo(int64_t agora, int64_t despertar)
{
    int64_t falta = despertar ? despertar - agora : SONO_ESPIAR_S;
    return falta < 1 ? 1 : falta < SONO_ESPIAR_S ? falta : SONO_ESPIAR_S;
}
