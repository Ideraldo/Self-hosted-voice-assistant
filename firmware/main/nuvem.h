// Tudo o que cruza a rede: o WebSocket da conversa (/ws), a transcricao
// (/stt) e a voz (/tts). Sao os mesmos tres enderecos que o cliente web usa.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "ajustes.h"

typedef enum {
    NUVEM_CONECTOU,   // o gateway aceitou o token
    NUVEM_CAIU,
    NUVEM_RECUSOU,    // token errado: tentar de novo nao resolve
    NUVEM_ESTADO,     // idle | thinking | speaking, vindo do gateway
    NUVEM_FALA,       // uma frase para dizer em voz alta
    NUVEM_ERRO,
} nuvem_tipo_t;

typedef struct {
    nuvem_tipo_t tipo;
    bool parado;           // NUVEM_ESTADO: o turno terminou
    bool espera_resposta;  // NUVEM_ESTADO: o gateway fez uma pergunta
    char *texto;           // NUVEM_FALA: e de quem recebe, que da free()
} nuvem_evento_t;

typedef void (*nuvem_ao_evento_t)(const nuvem_evento_t *evento);

void nuvem_iniciar(const ajustes_t *ajustes, nuvem_ao_evento_t ao_evento);
void nuvem_parar(void);  // token recusado: insistir nao resolve. Nunca de dentro do evento.
bool nuvem_enviar_frase(const char *texto);

// Manda o audio gravado e devolve o texto (free() por conta de quem chama).
// NULL = falhou; "" = nao havia fala.
char *nuvem_transcrever(const int16_t *pcm, size_t amostras);

// Abre a conexao dos pedidos antes de precisar dela: o aperto de mao do TLS leva
// mais de um segundo nesta placa, e cabe enquanto a pessoa ainda fala.
void nuvem_aquecer(void);

// Bateria agora, e quanto o ultimo sono durou e gastou.
void nuvem_anotar_bateria(int pct);
void nuvem_anotar_sono(int minutos, int gastou);

// Quanto a pessoa esperou. Segue no proximo pedido, como o resto.
void nuvem_fim_da_fala(int64_t quando);  // esp_timer da ultima palavra; 0 = esquece
void nuvem_primeiro_som(void);           // comecou a tocar: fecha a conta da espera

// Como foi tocar uma frase. Segue no proximo pedido e aparece no log do gateway.
void nuvem_anotar_voz(int falhas, bool cortada);

// Pede a voz da frase e entrega o WAV aos pedacos. `total` e 0 se o servidor nao
// disser o tamanho; `receber` devolve false para desistir. So volta no fim.
// Se a rede engasgar no meio, pede de novo e continua de onde parou.
typedef bool (*nuvem_receber_t)(void *contexto, const void *dados, int n, int total);
void nuvem_baixar_voz(const char *texto, nuvem_receber_t receber, void *contexto);
