#include "tarefas.h"
#include <assert.h>
#include <string.h>
#include <time.h>
#include "agenda.h"
#include "assistente.h"
#include "atualizar.h"
#include "esp_heap_caps.h"
#include "esp_netif_sntp.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs.h"
#include "rosto.h"

#define RELOGIO_CERTO 1700000000   // antes disso o relogio ainda e o de fabrica

static agenda_t *s_agenda;        // na PSRAM
static bool s_mudou;              // quem grava e a tarefa da agenda: a da rede tem pilha curta
static SemaphoreHandle_t s_trava;

static void guardar(void)
{
    nvs_handle_t h;
    esp_err_t e = nvs_open("agenda", NVS_READWRITE, &h);
    if (e == ESP_OK) {
        e = nvs_set_blob(h, "itens", s_agenda, offsetof(agenda_t, itens) + s_agenda->n * sizeof(agenda_item_t));
        if (e == ESP_OK) e = nvs_commit(h);
        nvs_close(h);
    }
    if (e != ESP_OK) rosto_depurar("agenda nao guardada: %s", esp_err_to_name(e));
}

static void recuperar(void)
{
    nvs_handle_t h;
    size_t n = sizeof(*s_agenda);
    if (nvs_open("agenda", NVS_READONLY, &h) != ESP_OK) return;
    bool ok = nvs_get_blob(h, "itens", s_agenda, &n) == ESP_OK && agenda_valida(s_agenda)
           && n == offsetof(agenda_t, itens) + s_agenda->n * sizeof(agenda_item_t);
    nvs_close(h);
    if (!ok) memset(s_agenda, 0, sizeof(*s_agenda));
}

static void vigiar(void *arg)
{
    (void)arg;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(500));
        atualizar_vigiar();
        time_t agora = time(NULL);
        if (agora < RELOGIO_CERTO) continue;
        agenda_item_t item;
        xSemaphoreTake(s_trava, portMAX_DELAY);
        int antes = s_agenda->n;
        bool venceu = agenda_vencido(s_agenda, agora, &item);
        if (venceu || s_mudou || s_agenda->n != antes) guardar();
        s_mudou = false;
        xSemaphoreGive(s_trava);
        if (venceu) assistente_vencido(&item);
    }
}

void tarefas_iniciar(void)
{
    setenv("TZ", "<-03>3", 1);   // Brasilia, sem horario de verao desde 2019
    tzset();
    s_trava = xSemaphoreCreateMutex();
    s_agenda = heap_caps_calloc(1, sizeof(*s_agenda), MALLOC_CAP_SPIRAM);
    assert(s_trava && s_agenda);
    recuperar();
    const esp_sntp_config_t cfg = ESP_NETIF_SNTP_DEFAULT_CONFIG_MULTIPLE(
        2, ESP_SNTP_SERVER_LIST("a.st1.ntp.br", "pool.ntp.org"));
    esp_netif_sntp_init(&cfg);
    if (xTaskCreate(vigiar, "agenda", 4096, NULL, 5, NULL) != pdPASS) rosto_depurar("sem memoria para os alarmes");
}

int64_t tarefas_proximo(void)
{
    if (!s_agenda) return 0;
    int64_t proximo = 0;
    xSemaphoreTake(s_trava, portMAX_DELAY);
    for (int i = 0; i < s_agenda->n; i++) {
        int64_t q = s_agenda->itens[i].quando;
        if (!proximo || q < proximo) proximo = q;
    }
    xSemaphoreGive(s_trava);
    return proximo;
}

static int numero(const cJSON *args, const char *nome, int padrao)
{
    const cJSON *v = cJSON_GetObjectItem(args, nome);
    return cJSON_IsNumber(v) ? v->valueint : padrao;
}

static const char *texto(const cJSON *args, const char *nome)
{
    const char *t = cJSON_GetStringValue(cJSON_GetObjectItem(args, nome));
    return t && *t ? t : NULL;
}

static int qual(const char *valor, const char *const *nomes, int n, int padrao)
{
    for (int i = 0; valor && i < n; i++) if (strcmp(valor, nomes[i]) == 0) return i;
    return padrao;
}

bool tarefas_executar(const char *nome, const cJSON *args, char *frase, size_t tam, bool *pergunta)
{
    static const char *const DIAS[] = {"domingo", "segunda", "terca", "quarta", "quinta", "sexta", "sabado"};
    static const char *const REPETIR[] = {"nao", "todo_dia", "dias_uteis"};
    static const char *const TIPOS[] = {"", "timer", "alarme", "lembrete"};

    *pergunta = false;
    if (strcmp(nome, "atualizar_aparelho") == 0) { atualizar_pedir(frase, tam); return true; }

    bool criar_t = !strcmp(nome, "criar_timer"), criar_a = !strcmp(nome, "criar_alarme");
    bool criar_l = !strcmp(nome, "criar_lembrete"), listar = !strcmp(nome, "listar_agendamentos");
    if (!criar_t && !criar_a && !criar_l && !listar && strcmp(nome, "cancelar_agendamento")) return false;

    time_t agora = time(NULL);
    if (agora < RELOGIO_CERTO) {
        strlcpy(frase, "Ainda não acertei meu relógio. Tenta de novo daqui a pouquinho.", tam);
        return true;
    }
    const char *d = texto(args, "dia");
    int dia = !d ? AG_SEM_DIA : !strcmp(d, "hoje") ? AG_HOJE : !strcmp(d, "amanha") ? AG_AMANHA : qual(d, DIAS, 7, AG_SEM_DIA);
    int repetir = qual(texto(args, "repetir"), REPETIR, 3, AG_UMA_VEZ);
    int hora = numero(args, "hora", -1), minuto = numero(args, "minuto", 0), segundos = numero(args, "segundos", 0);
    const char *assunto = texto(args, "texto");

    xSemaphoreTake(s_trava, portMAX_DELAY);
    if (criar_t) agenda_timer(s_agenda, agora, segundos, frase, tam);
    else if (criar_a) agenda_marcar(s_agenda, agora, AG_ALARME, hora, minuto, dia, repetir, NULL, frase, tam);
    else if (criar_l && !assunto) { strlcpy(frase, "Te lembrar de quê?", tam); *pergunta = true; }
    else if (criar_l && segundos > 0) agenda_lembrar_em(s_agenda, agora, segundos, assunto, frase, tam);
    else if (criar_l && hora < 0) { strlcpy(frase, "Que horas eu te lembro?", tam); *pergunta = true; }
    else if (criar_l) agenda_marcar(s_agenda, agora, AG_LEMBRETE, hora, minuto, dia, repetir, assunto, frase, tam);
    else if (listar) agenda_listar(s_agenda, agora, frase, tam);
    else *pergunta = agenda_cancelar(s_agenda, agora, qual(texto(args, "alvo"), TIPOS, 4, 0), hora, minuto, assunto,
                                     cJSON_IsTrue(cJSON_GetObjectItem(args, "todos")), frase, tam);
    if (!listar) s_mudou = true;
    xSemaphoreGive(s_trava);
    return true;
}
