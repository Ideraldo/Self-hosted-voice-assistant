#include "assistente.h"
#include <stdlib.h>
#include <string.h>
#include "esp_heap_caps.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "nuvem.h"
#include "rosto.h"
#include "som.h"

#define GRAVACAO_MAXIMA_S 20
#define RESPOSTA_MAXIMA_MS 45000  // sem noticia do gateway por isto: desiste do turno

typedef enum { EV_TOQUE, EV_NUVEM, EV_BIPE } origem_t;
typedef struct {
    origem_t origem;
    nuvem_evento_t nuvem;
} evento_t;

static QueueHandle_t s_fila;
static int16_t *s_pcm;
static const size_t s_capacidade = (size_t)GRAVACAO_MAXIMA_S * SOM_TAXA_DE_GRAVACAO;

// O toque tem tres sentidos, conforme o momento. Os dois primeiros sao
// bandeiras lidas pelo laco que esta gravando ou tocando; so o terceiro vira
// evento na fila.
static volatile bool s_gravando, s_falando, s_parar_gravacao, s_parar_fala;

void assistente_toque(void)
{
    if (s_gravando) {
        s_parar_gravacao = true;   // "ja falei, pode mandar"
    } else if (s_falando) {
        s_parar_fala = true;       // "ja entendi, pode parar"
    } else if (s_fila) {
        evento_t e = {.origem = EV_TOQUE};
        xQueueSend(s_fila, &e, 0);
    }
}

void assistente_volume(int passo)
{
    rosto_volume(som_volume_mudar(passo));
    if (!s_gravando && !s_falando && s_fila) {
        evento_t e = {.origem = EV_BIPE};  // quem toca e a tarefa principal
        xQueueSend(s_fila, &e, 0);
    }
}

static void ao_evento_da_nuvem(const nuvem_evento_t *evento)
{
    evento_t e = {.origem = EV_NUVEM, .nuvem = *evento};
    if (xQueueSend(s_fila, &e, pdMS_TO_TICKS(200)) != pdTRUE) free(evento->texto);
}

// Devolve true se uma frase seguiu para o gateway.
static bool ouvir(void)
{
    rosto_estado(ROSTO_OUVINDO);
    size_t amostras = 0;
    s_parar_gravacao = false;
    s_gravando = true;
    gravacao_t g = som_gravar(s_pcm, s_capacidade, &amostras, &s_parar_gravacao);
    s_gravando = false;

    if (g != GRAVACAO_COM_FALA) {
        if (g == GRAVACAO_FALHOU) rosto_confuso();
        rosto_estado(ROSTO_PARADO);
        return false;
    }

    rosto_estado(ROSTO_PENSANDO);
    char *texto = nuvem_transcrever(s_pcm, amostras);
    bool enviado = false;
    if (!texto) {
        rosto_confuso();
    } else if (texto[0] != '\0') {
        rosto_depurar("ouvi: %s", texto);
        enviado = nuvem_enviar_frase(texto);
        if (!enviado) { rosto_depurar("sem conexao para mandar"); rosto_confuso(); }
    } else {
        // Antes ele so voltava a ficar parado, e parecia ter ignorado a pessoa.
        rosto_depurar("nao entendi nenhuma palavra");
        rosto_confuso();
    }
    free(texto);
    if (!enviado) rosto_estado(ROSTO_PARADO);
    return enviado;
}

void assistente_rodar(const ajustes_t *ajustes)
{
    s_fila = xQueueCreate(24, sizeof(evento_t));
    s_pcm = heap_caps_malloc(s_capacidade * sizeof(int16_t), MALLOC_CAP_SPIRAM);
    assert(s_fila && s_pcm);

    nuvem_iniciar(ajustes, ao_evento_da_nuvem);

    bool no_ar = false, em_turno = false, calado = false, falou = false, ja_apitou = false;
    for (;;) {
        evento_t e;
        TickType_t espera = em_turno ? pdMS_TO_TICKS(RESPOSTA_MAXIMA_MS) : portMAX_DELAY;
        if (xQueueReceive(s_fila, &e, espera) != pdTRUE) {
            // O gateway sumiu no meio do turno: melhor admitir que ficar "pensando".
            rosto_depurar("o servidor nao respondeu");
            em_turno = false;
            rosto_confuso();
            rosto_estado(no_ar ? ROSTO_PARADO : ROSTO_FORA_DO_AR);
            continue;
        }

        if (e.origem == EV_TOQUE) {
            if (!no_ar) rosto_confuso();
            else if (!em_turno) { em_turno = ouvir(); calado = falou = false; }
            continue;
        }

        if (e.origem == EV_BIPE) {
            if (!em_turno) som_bipe();
            continue;
        }

        switch (e.nuvem.tipo) {
        case NUVEM_CONECTOU:
            no_ar = true;
            rosto_aviso("%s", "");
            rosto_depurar("conectado: toque para falar");
            if (!ja_apitou) { ja_apitou = true; som_bipe(); }
            rosto_estado(ROSTO_PARADO);
            break;
        case NUVEM_CAIU:
            no_ar = em_turno = false;
            rosto_depurar("a conexao caiu; tentando de novo");
            rosto_estado(ROSTO_FORA_DO_AR);
            break;
        case NUVEM_RECUSOU:
            nuvem_parar();
            rosto_aviso("O gateway recusou o token.\n\nSegure o botao KEY ao ligar\npara configurar de novo.");
            break;
        case NUVEM_FALA:
            rosto_depurar("digo: %s", e.nuvem.texto);
            if (!calado) {
                rosto_estado(ROSTO_FALANDO);
                s_parar_fala = false;
                s_falando = true;
                nuvem_falar(e.nuvem.texto, &s_parar_fala);
                s_falando = false;
                falou = true;
                // Interrompido: as frases que ainda vierem deste turno nao tocam.
                if (s_parar_fala) calado = true;
            }
            free(e.nuvem.texto);
            break;
        case NUVEM_ESTADO:
            if (!e.nuvem.parado) break;
            em_turno = false;
            if (e.nuvem.espera_resposta && !calado) {
                // O gateway fez uma pergunta: reabre o microfone sem toque.
                em_turno = ouvir();
                calado = falou = false;
            } else if (no_ar) {
                if (falou) rosto_alegre();
                rosto_estado(ROSTO_PARADO);
            }
            break;
        case NUVEM_ERRO:
            rosto_depurar("o servidor mandou um erro");
            rosto_confuso();
            break;
        }
    }
}
