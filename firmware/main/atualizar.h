// Atualizacao por Wi-Fi: baixa o programa publicado na release do GitHub e troca.
// Se o novo nao conseguir falar com o gateway, o antigo volta sozinho.
#pragma once
#include <stddef.h>

void atualizar_pedir(char *frase, size_t tam);   // comeca em segundo plano
void atualizar_deu_certo(void);                  // falou com o gateway: a versao fica
void atualizar_vigiar(void);                     // de tempos em tempos: desfaz a que nao deu
