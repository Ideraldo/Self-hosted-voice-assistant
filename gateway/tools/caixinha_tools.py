"""O que a caixinha (firmware/main/tarefas.c) executa sozinha.

Mesma ideia de `device_tools`, com o que só ela sabe: repetir alarme, lembrete com
assunto, e se atualizar pelo Wi-Fi. A frase volta pronta da placa. Quem recebe
esta lista é decidido na `Session`, pelo nome com que o aparelho se apresenta.
"""

from __future__ import annotations

from gateway.llm.base import Tool

_DIA = {
    "type": "string",
    "enum": ["hoje", "amanha", "domingo", "segunda", "terca", "quarta", "quinta", "sexta", "sabado"],
    "description": "So se a pessoa disser o dia. Omitido, vale a proxima vez que der essa hora.",
}
_REPETIR = {
    "type": "string",
    "enum": ["nao", "todo_dia", "dias_uteis"],
    "description": "'todo dia', 'de segunda a sexta'. Omita se for uma vez so.",
}
_HORA = {
    "type": "integer",
    "description": "0 a 23. 'Sete da noite' = 19. Sem periodo dito, use o mais provavel.",
}
_MINUTO = {"type": "integer", "description": "0 a 59."}

CAIXINHA_TOOLS: list[Tool] = [
    Tool(
        name="criar_timer",
        description=(
            "Contagem regressiva que toca no fim: 'timer de dez minutos', 'me avisa em "
            "meia hora'. Se a pessoa disser do que e o aviso, use criar_lembrete."
        ),
        parameters={
            "type": "object",
            "properties": {
                "segundos": {"type": "integer", "description": "'Uma hora e meia' = 5400."}
            },
            "required": ["segundos"],
        },
    ),
    Tool(
        name="criar_alarme",
        description=(
            "Alarme num horario do relogio: 'me acorda as sete e meia', 'alarme as seis de "
            "segunda a sexta'. Nao calcule datas: mande o que foi dito."
        ),
        parameters={
            "type": "object",
            "properties": {"hora": _HORA, "minuto": _MINUTO, "dia": _DIA, "repetir": _REPETIR},
            "required": ["hora", "minuto"],
        },
    ),
    Tool(
        name="criar_lembrete",
        description=(
            "Avisa em voz alta de alguma coisa, na hora certa: 'me lembra de tomar o remedio "
            "as oito', 'me lembra de tirar o bolo em vinte minutos'. Mande `segundos` quando "
            "for daqui a um tempo, ou `hora` e `minuto` quando for um horario."
        ),
        parameters={
            "type": "object",
            "properties": {
                "texto": {
                    "type": "string",
                    "description": "Do que lembrar, comecando pelo verbo: 'tomar o remédio'.",
                },
                "segundos": {"type": "integer"},
                "hora": _HORA,
                "minuto": _MINUTO,
                "dia": _DIA,
                "repetir": _REPETIR,
            },
            "required": ["texto"],
        },
    ),
    Tool(
        name="listar_agendamentos",
        description="Diz os timers, alarmes e lembretes marcados e quanto falta.",
        parameters={"type": "object", "properties": {}},
    ),
    Tool(
        name="cancelar_agendamento",
        description=(
            "Cancela timer, alarme ou lembrete. Mande so o que a pessoa disse; se sobrar mais "
            "de um, o aparelho pergunta qual."
        ),
        parameters={
            "type": "object",
            "properties": {
                "alvo": {"type": "string", "enum": ["timer", "alarme", "lembrete"]},
                "hora": {"type": "integer", "description": "'O das sete' = 7."},
                "minuto": _MINUTO,
                "texto": {"type": "string", "description": "Uma palavra do assunto do lembrete."},
                "todos": {"type": "boolean", "description": "So se pedirem para cancelar todos."},
            },
        },
    ),
    Tool(
        name="atualizar_aparelho",
        description=(
            "Procura e instala uma versao nova do proprio Ideraldinho pelo Wi-Fi. Use SO quando "
            "pedirem: 'se atualiza', 'tem versao nova?'."
        ),
        parameters={"type": "object", "properties": {}},
    ),
]

CAIXINHA_TOOL_NAMES = frozenset(t.name for t in CAIXINHA_TOOLS)
