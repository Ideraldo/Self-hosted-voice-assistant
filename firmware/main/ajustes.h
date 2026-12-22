// O que o aparelho precisa saber e nao pode ir no binario: Wi-Fi, endereco do
// gateway e o token. Fica na NVS e e preenchido pelo portal (portal.c).
#pragma once
#include <stdbool.h>

typedef struct {
    char ssid[33];
    char senha[65];
    char host[96];   // ex.: ideraldinho.ideraldo.com
    char token[129];
} ajustes_t;

void ajustes_iniciar(void);
bool ajustes_ler(ajustes_t *a);            // false = ainda nao configurado
bool ajustes_gravar(const ajustes_t *a);
void ajustes_apagar(void);

int ajustes_ler_volume(int padrao);
void ajustes_gravar_volume(int volume);
bool ajustes_ler_por_nome(void);          // de fabrica: atende pelo nome
void ajustes_gravar_por_nome(bool por_nome);
