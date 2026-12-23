// O que a caixinha executa sozinha: timer, alarme, lembrete e atualizar-se. O
// gateway so entende o pedido; quem guarda e toca e a placa, mesmo sem internet.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include "cJSON.h"

void tarefas_iniciar(void);   // depois do Wi-Fi: acerta o relogio e volta a vigiar a agenda

// Executa uma ferramenta pedida pelo gateway. `frase` sai pronta para ser falada.
// false = nao conhece. `pergunta` = a frase espera resposta.
bool tarefas_executar(const char *nome, const cJSON *args, char *frase, size_t tam, bool *pergunta);
