// Wi-Fi: como cliente da rede de casa, ou como ponto de acesso do portal.
#pragma once
#include <stdbool.h>

void rede_iniciar(void);
void rede_conectar(const char *ssid, const char *senha);
bool rede_esperar(int ms);   // true quando ha IP
bool rede_no_ar(void);
void rede_ponto_de_acesso(const char *nome, const char *senha);  // senha: 8+ caracteres
// Cochilando na bateria: o radio dorme entre um aviso do roteador e outro.
void rede_economizar(bool sim);
