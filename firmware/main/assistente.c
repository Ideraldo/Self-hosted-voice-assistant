#include "assistente.h"
#include "atualizar.h"
#include <ctype.h>
#include <stdlib.h>
#include <string.h>
#include "chamado.h"
#include "energia.h"
#include "esp_heap_caps.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include "nuvem.h"
#include "rede.h"
#include "rosto.h"
#include "som.h"
#include "voz.h"

#define GRAVACAO_MAXIMA_S 20
#define RESPOSTA_MAXIMA_MS 45000  // sem noticia do gateway por isto: desiste do turno

// Certeza minima para acordar. Subir se ele acordar sozinho, descer se nao
// atender; o debug mostra a certeza de cada quase.
#define CERTEZA 0.70f
#define ANTES_MS 1500             // o nome entra na gravacao: ajuda o Whisper e confirma a chamada
#define PRIORIDADE_ESCUTANDO 7    // acima da tela: desenhar nao pode comer pedacos do microfone

typedef enum { EV_TOQUE, EV_NUVEM, EV_BIPE, EV_MODO, EV_CHAMADO, EV_VENCIDO, EV_DIZER, EV_DORMIR } origem_t;
typedef struct {
    origem_t origem;
    nuvem_evento_t nuvem;
    voz_t *voz;   // NUVEM_FALA: ja sendo baixada; NULL = nao vai tocar
    void *coisa;  // VENCIDO: agenda_item_t; DIZER: a frase. free() de quem recebe
} evento_t;

static QueueHandle_t s_fila;
static int16_t *s_pcm;
static const size_t s_capacidade = (size_t)GRAVACAO_MAXIMA_S * SOM_TAXA_DE_GRAVACAO;

// O toque tem tres sentidos, conforme o momento. Os dois primeiros sao
// bandeiras lidas pelo laco que esta gravando ou tocando; so o terceiro vira
// evento na fila.
static volatile bool s_gravando, s_falando, s_parar_gravacao, s_parar_fala;
// A pessoa interrompeu: o resto da resposta nem e baixado.
static volatile bool s_calado;
static volatile bool s_por_nome;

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
    // A voz comeca a baixar ja, enquanto a frase anterior ainda toca.
    if (evento->tipo == NUVEM_FALA && !s_calado) e.voz = voz_pedir(evento->texto);
    if (xQueueSend(s_fila, &e, pdMS_TO_TICKS(200)) != pdTRUE) {
        free(evento->texto);
        voz_soltar(e.voz);
    }
}

bool assistente_modo_alternar(void)
{
    s_por_nome = !s_por_nome;
    ajustes_gravar_por_nome(s_por_nome);
    evento_t e = {.origem = EV_MODO};    // tira a tarefa principal da espera em que esta
    if (s_fila) xQueueSend(s_fila, &e, 0);
    return s_por_nome;
}

bool assistente_dormir(void)
{
    if (!s_fila) return false;
    evento_t e = {.origem = EV_DORMIR};
    xQueueSend(s_fila, &e, 0);
    return true;
}

static void por_na_fila(origem_t origem, void *coisa)
{
    evento_t e = {.origem = origem, .coisa = coisa};
    // Espera: um alarme nao pode se perder porque a fila estava cheia.
    if (!coisa || !s_fila || xQueueSend(s_fila, &e, pdMS_TO_TICKS(30000)) != pdTRUE) free(coisa);
}

void assistente_vencido(const agenda_item_t *item)
{
    agenda_item_t *copia = malloc(sizeof(*copia));
    if (copia) *copia = *item;
    por_na_fila(EV_VENCIDO, copia);
}

void assistente_dizer(const char *texto)
{
    por_na_fila(EV_DIZER, strdup(texto));
}

// ---------- timer, alarme e lembrete ----------

static void falar(const char *texto)
{
    voz_t *v = voz_pedir(texto);
    voz_tocar(v, &s_parar_fala);
    voz_soltar(v);
}

static void esperar_toque(int ms)
{
    for (int t = 0; t < ms && !s_parar_fala; t += 50) vTaskDelay(pdMS_TO_TICKS(50));
}

// Toca ate alguem encostar na tela. So o lembrete precisa de internet, para ser
// falado; sem ela o aviso toca e o texto fica na tela.
static void tocar_vencido(const agenda_item_t *i, bool no_ar)
{
    char tela[160], frase[AGENDA_TEXTO + 32];
    if (i->tipo == AG_ALARME) snprintf(tela, sizeof(tela), "%02d:%02d\n\nToque para parar", i->hora, i->minuto);
    else if (i->tipo == AG_TIMER) snprintf(tela, sizeof(tela), "Acabou o tempo!\n\nToque para parar");
    else snprintf(tela, sizeof(tela), "Lembrete\n\n%s\n\nToque para parar", i->texto);
    snprintf(frase, sizeof(frase), "Ei! Lembrete: %s.", i->texto);

    s_parar_fala = false;
    s_falando = true;           // o toque na tela vira "pode parar"
    rosto_estado(ROSTO_FALANDO);
    rosto_por_cima(tela);
    int64_t inicio = esp_timer_get_time();
    if (i->tipo == AG_LEMBRETE) {
        for (int vez = 0; vez < 5 && !s_parar_fala; vez++) {
            som_aviso();
            if (no_ar && !s_parar_fala) falar(frase);
            esperar_toque(vez ? 30000 : 8000);
        }
    } else {
        const int dura_s = i->tipo == AG_ALARME ? 600 : 120;
        for (;;) {
            int s = (int)((esp_timer_get_time() - inicio) / 1000000);
            if (s_parar_fala || s >= dura_s) break;
            som_alarme(s >= 30 ? 1.0f : 0.2f + 0.8f * s / 30, &s_parar_fala);  // vai subindo
            esperar_toque(900);
        }
    }
    s_falando = false;
    rosto_por_cima(NULL);
}

// ---------- a espera pelo nome ----------

#define BLOCO CHAMADO_PASSO
#define ANTES (ANTES_MS * SOM_TAXA_DE_GRAVACAO / 1000 / BLOCO)   // em blocos
static int16_t *s_volta;          // os ultimos ANTES blocos, em roda
static fala_estado_t s_fundo;
static size_t s_antes;            // amostras do nome ja no comeco de s_pcm

// Ouve ate chamarem pelo nome ou chegar outro evento.
static void esperar_o_nome(evento_t *e)
{
    UBaseType_t prioridade = uxTaskPriorityGet(NULL);
    vTaskPrioritySet(NULL, PRIORIDADE_ESCUTANDO);
    rosto_escutando(true);
    chamado_zerar();
    fala_iniciar(&s_fundo);
    int i = 0, cheios = 0;
    float maior = 0;
    bool microfone = som_escutar();
    while (xQueueReceive(s_fila, e, microfone ? 0 : portMAX_DELAY) != pdTRUE) {
        int16_t *bloco = s_volta + i * BLOCO;
        float nivel;
        microfone = som_bloco(bloco, &nivel);
        if (!microfone) continue;   // com defeito, espera so os outros eventos
        i = (i + 1) % ANTES;
        if (cheios < ANTES) cheios++;
        fala_bloco(&s_fundo, nivel);
        int64_t antes = esp_timer_get_time();
        float certeza = chamado_ouvir(bloco);
        static int64_t gasto;
        static int passos;
        gasto += esp_timer_get_time() - antes;
        if (++passos == 500) rosto_depurar("ouvido: %.1f ms a cada 20", gasto / 500000.0);
        if (chamado_confirmar(certeza, CERTEZA)) {
            // Desenrola a roda para o comeco da gravacao.
            for (int k = 0; k < cheios; k++) {
                memcpy(s_pcm + k * BLOCO, s_volta + ((i + ANTES - cheios + k) % ANTES) * BLOCO, BLOCO * sizeof(int16_t));
            }
            s_antes = (size_t)cheios * BLOCO;
            *e = (evento_t){.origem = EV_CHAMADO};
            break;
        }
        // Os quases, para acertar CERTEZA com o aparelho no quarto.
        if (certeza > maior) maior = certeza;
        if (certeza < 0.1f) {
            if (maior > 0.4f) rosto_depurar("quase: %.2f", maior);
            maior = 0;
        }
    }
    rosto_escutando(false);
    vTaskPrioritySet(NULL, prioridade);
}

// O Whisper escreve o nome de muitos jeitos ("Hideraldinho", "e de raldinho").
static bool tem_o_nome(const char *texto)
{
    char limpo[256];
    int n = 0;
    for (const char *p = texto; *p && n < (int)sizeof(limpo) - 1; p++) {
        if (isalpha((unsigned char)*p)) limpo[n++] = tolower((unsigned char)*p);
    }
    limpo[n] = '\0';
    static const char *const pedacos[] = {"dinh", "deral", "iral", "eral", "raldi", "ideir", "draldi", "raud"};
    for (size_t i = 0; i < sizeof(pedacos) / sizeof(pedacos[0]); i++) if (strstr(limpo, pedacos[i])) return true;
    return false;
}

// Devolve true se uma frase seguiu para o gateway.
static bool ouvir(bool pelo_nome)
{
    rosto_estado(ROSTO_OUVINDO);
    rede_economizar(false);
    voz_aquecer();
    size_t amostras = pelo_nome ? s_antes : 0;
    s_parar_gravacao = false;
    s_gravando = true;
    gravacao_t g = som_gravar(s_pcm, s_capacidade, &amostras, &s_parar_gravacao, pelo_nome ? &s_fundo : NULL);
    s_gravando = false;
    // A espera comeca na ultima palavra, e nao quando o detector se convence.
    nuvem_fim_da_fala(g == GRAVACAO_COM_FALA
                      ? esp_timer_get_time() - (s_parar_gravacao ? 0 : FALA_SILENCIO_MS * 1000LL) : 0);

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
        // Segunda conferencia: a rede daqui e pequena, e o Whisper ouviu o mesmo som.
        bool comigo = !pelo_nome || tem_o_nome(texto);
        enviado = comigo && nuvem_enviar_frase(texto);
        if (!comigo) rosto_depurar("nao era comigo");
        else if (!enviado) { rosto_depurar("sem conexao para mandar"); rosto_confuso(); }
    } else {
        // Antes ele so voltava a ficar parado, e parecia ter ignorado a pessoa.
        rosto_depurar("nao entendi nenhuma palavra");
        rosto_confuso();
    }
    free(texto);
    if (!enviado) { nuvem_fim_da_fala(0); rosto_estado(ROSTO_PARADO); }
    return enviado;
}

void assistente_rodar(const ajustes_t *ajustes)
{
    s_fila = xQueueCreate(24, sizeof(evento_t));
    s_pcm = heap_caps_malloc(s_capacidade * sizeof(int16_t), MALLOC_CAP_SPIRAM);
    assert(s_fila && s_pcm);

    voz_iniciar();
    s_volta = heap_caps_malloc(ANTES * BLOCO * sizeof(int16_t), MALLOC_CAP_SPIRAM);
    bool sabe_ouvir = s_volta && chamado_preparar();
    if (!sabe_ouvir) rosto_depurar("sem memoria para ouvir o nome");
    s_por_nome = ajustes_ler_por_nome();

    nuvem_iniciar(ajustes, ao_evento_da_nuvem);

    bool no_ar = false, em_turno = false, falou = false, ja_apitou = false;
    for (;;) {
        evento_t e;
        TickType_t espera = em_turno ? pdMS_TO_TICKS(RESPOSTA_MAXIMA_MS) : portMAX_DELAY;
        if (sabe_ouvir && s_por_nome && no_ar && !em_turno) {
            esperar_o_nome(&e);
        } else if (xQueueReceive(s_fila, &e, espera) != pdTRUE) {
            // O gateway sumiu no meio do turno: melhor admitir que ficar "pensando".
            rosto_depurar("o servidor nao respondeu");
            em_turno = false;
            rosto_confuso();
            rosto_estado(no_ar ? ROSTO_PARADO : ROSTO_FORA_DO_AR);
            continue;
        }

        if (e.origem == EV_TOQUE) {
            if (!no_ar) rosto_confuso();
            else if (!em_turno) { s_calado = falou = false; em_turno = ouvir(false); }
            continue;
        }

        if (e.origem == EV_CHAMADO) {
            rosto_depurar("me chamaram");
            s_calado = falou = false;
            em_turno = ouvir(true);
            continue;
        }

        if (e.origem == EV_MODO) continue;

        if (e.origem == EV_DORMIR) {
            // O pedido pode ter esperado na fila atras de uma conversa.
            if (!em_turno && energia_quer_dormir()) { nuvem_parar(); energia_dormir(); }
            continue;
        }

        if (e.origem == EV_VENCIDO) {
            tocar_vencido(e.coisa, no_ar);
            free(e.coisa);
            rosto_estado(em_turno ? ROSTO_PENSANDO : no_ar ? ROSTO_PARADO : ROSTO_FORA_DO_AR);
            continue;
        }

        if (e.origem == EV_DIZER) {
            if (no_ar) {
                s_parar_fala = false;
                s_falando = true;
                rosto_estado(ROSTO_FALANDO);
                falar(e.coisa);
                s_falando = false;
                rosto_estado(em_turno ? ROSTO_PENSANDO : ROSTO_PARADO);
            }
            free(e.coisa);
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
            if (!ja_apitou) { ja_apitou = true; if (!energia_quieto()) som_bipe(); }
            rosto_estado(ROSTO_PARADO);
            atualizar_deu_certo();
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
            if (!s_calado) {
                rosto_estado(ROSTO_FALANDO);
                s_parar_fala = false;
                s_falando = true;
                voz_tocar(e.voz, &s_parar_fala);
                s_falando = false;
                falou = true;
                // Interrompido: as frases que ainda vierem deste turno nao tocam.
                if (s_parar_fala) s_calado = true;
            }
            voz_soltar(e.voz);
            free(e.nuvem.texto);
            break;
        case NUVEM_ESTADO:
            if (!e.nuvem.parado) break;
            em_turno = false;
            nuvem_fim_da_fala(0);
            if (e.nuvem.espera_resposta && !s_calado) {
                // O gateway fez uma pergunta: reabre o microfone sem toque.
                falou = false;
                em_turno = ouvir(false);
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
