// Timers, alarmes e lembretes: o que esta marcado, quando vence e como se fala.
// Conta pura, testada no PC (tests/test_firmware_agenda.py). Quem guarda, toca e
// fala com a rede e tarefas.c.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define AGENDA_MAX 16
#define AGENDA_TEXTO 96

typedef enum { AG_TIMER = 1, AG_ALARME, AG_LEMBRETE } agenda_tipo_t;
typedef enum { AG_UMA_VEZ, AG_TODO_DIA, AG_DIAS_UTEIS } agenda_repetir_t;

typedef struct {
    int64_t quando;              // segundos desde 1970
    int32_t duracao;             // timer: o que foi pedido
    uint8_t tipo, repetir, hora, minuto;
    char texto[AGENDA_TEXTO];    // lembrete: do que
} agenda_item_t;

typedef struct {
    int32_t versao, n;
    agenda_item_t itens[AGENDA_MAX];
} agenda_t;

#define AG_SEM_DIA (-1)          // `dia`: a proxima vez que der essa hora
#define AG_HOJE 100
#define AG_AMANHA 101            // ou 0 (domingo) a 6 (sabado)

// Todas escrevem em `frase` o que dizer, em portugues falado.
bool agenda_timer(agenda_t *a, int64_t agora, int segundos, char *frase, size_t tam);
bool agenda_marcar(agenda_t *a, int64_t agora, agenda_tipo_t tipo, int hora, int minuto, int dia,
                   agenda_repetir_t repetir, const char *texto, char *frase, size_t tam);
bool agenda_lembrar_em(agenda_t *a, int64_t agora, int segundos, const char *texto, char *frase, size_t tam);
void agenda_listar(const agenda_t *a, int64_t agora, char *frase, size_t tam);

// `tipo` 0, `hora` -1 e `texto` NULL querem dizer "nao disse". Devolve true se a
// frase e uma pergunta: ha mais de um, e escolher por conta apagaria o errado.
bool agenda_cancelar(agenda_t *a, int64_t agora, int tipo, int hora, int minuto, const char *texto,
                     bool todos, char *frase, size_t tam);

// Tira o proximo vencido e poe em `item`; o que repete volta marcado para a
// proxima vez. Alarme e timer com mais de 10 min de atraso (aparelho desligado)
// sao descartados; lembrete atrasado ainda vale.
bool agenda_vencido(agenda_t *a, int64_t agora, agenda_item_t *item);
bool agenda_valida(const agenda_t *a);
