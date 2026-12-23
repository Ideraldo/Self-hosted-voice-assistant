"""O cliente nativo da Anthropic: o que ele manda, e o que ele lê do fluxo.

Como em `test_llm_nuvem.py`, nada toca a rede: o "provedor" é um
`httpx.MockTransport`. Metade do que importa é o corpo do pedido, porque a API
recusa o histórico inteiro por um bloco fora do lugar.

O que estes testes não provam é que a API real se comporta como a falsa. A
prova é a bancada (`lab/run_llm.py`), com chave.
"""

from __future__ import annotations

import json

import httpx
import pytest

from gateway.config import LLMConfig
from gateway.conversation.history import Conversation
from gateway.llm.anthropic import AnthropicProvider, _converter
from gateway.llm.base import Message, Tool
from gateway.llm.openai_compat import ErroHTTP

CHAVE = "sk-ant-segredo-que-nao-pode-vazar"

TIMER = Tool(
    name="criar_timer",
    description="Cria um timer.",
    parameters={"type": "object", "properties": {"segundos": {"type": "integer"}}},
)
LISTAR = Tool(name="listar_agendamentos", description="Lista timers e alarmes.")


def sse(*eventos: dict, fim: bool = True) -> httpx.Response:
    todos = [{"type": "message_start", "message": {"role": "assistant"}}, *eventos]
    if fim:
        todos += [
            {"type": "message_delta", "delta": {"stop_reason": "end_turn"}},
            {"type": "message_stop"},
        ]
    linhas = [f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in todos]
    return httpx.Response(
        200, content="".join(linhas).encode(), headers={"content-type": "text/event-stream"}
    )


def texto(indice: int, *pedacos: str) -> list[dict]:
    return [
        {"type": "content_block_start", "index": indice, "content_block": {"type": "text", "text": ""}},
        *[
            {"type": "content_block_delta", "index": indice, "delta": {"type": "text_delta", "text": p}}
            for p in pedacos
        ],
        {"type": "content_block_stop", "index": indice},
    ]


def ferramenta(indice: int, call_id: str, nome: str, *pedacos: str) -> list[dict]:
    return [
        {
            "type": "content_block_start",
            "index": indice,
            "content_block": {"type": "tool_use", "id": call_id, "name": nome, "input": {}},
        },
        *[
            {
                "type": "content_block_delta",
                "index": indice,
                "delta": {"type": "input_json_delta", "partial_json": p},
            }
            for p in pedacos
        ],
        {"type": "content_block_stop", "index": indice},
    ]


def pensamento(indice: int, rascunho: str) -> list[dict]:
    return [
        {"type": "content_block_start", "index": indice, "content_block": {"type": "thinking", "thinking": ""}},
        {"type": "content_block_delta", "index": indice, "delta": {"type": "thinking_delta", "thinking": rascunho}},
        {"type": "content_block_delta", "index": indice, "delta": {"type": "signature_delta", "signature": "abc"}},
        {"type": "content_block_stop", "index": indice},
    ]


class Servidor:
    def __init__(self, *respostas: httpx.Response) -> None:
        self._respostas = list(respostas)
        self.corpos: list[dict] = []
        self.pedidos: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.pedidos.append(request)
        self.corpos.append(json.loads(request.content))
        return self._respostas.pop(0)


def provedor(servidor: Servidor, **kwargs) -> AnthropicProvider:
    return AnthropicProvider(
        model="claude-haiku-5-5",
        api_key=CHAVE,
        transport=httpx.MockTransport(servidor),
        **kwargs,
    )


async def coletar(p: AnthropicProvider, history, tools=()):
    return [d async for d in p.respond(list(history), list(tools))]


OLA = [Message(role="system", content="Voce e o Ideraldinho."), Message(role="user", content="oi")]


# ---------- o que sai ----------


async def test_o_pedido_tem_o_formato_da_api():
    servidor = Servidor(sse(*texto(0, "Oi.")))
    await coletar(provedor(servidor), OLA, [TIMER, LISTAR])

    pedido, corpo = servidor.pedidos[0], servidor.corpos[0]
    assert str(pedido.url) == "https://api.anthropic.com/v1/messages"
    assert pedido.headers["x-api-key"] == CHAVE
    assert pedido.headers["anthropic-version"]
    assert corpo["model"] == "claude-haiku-5-5"
    assert corpo["stream"] is True
    assert corpo["max_tokens"] > 0
    # O sistema sai da lista de mensagens e vira campo proprio.
    assert all(m["role"] != "system" for m in corpo["messages"])
    assert corpo["system"][0]["text"] == "Voce e o Ideraldinho."
    assert corpo["tools"][0] == {
        "name": "criar_timer",
        "description": "Cria um timer.",
        "input_schema": TIMER.parameters,
    }
    # Ferramenta sem parametro ainda precisa de um esquema de objeto.
    assert corpo["tools"][1]["input_schema"] == {"type": "object", "properties": {}}


async def test_o_cache_cobre_ferramentas_e_sistema_e_nao_o_historico():
    servidor = Servidor(sse(*texto(0, "Oi.")))
    await coletar(provedor(servidor), OLA, [TIMER])
    corpo = servidor.corpos[0]
    assert corpo["system"][-1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
    assert "cache_control" not in json.dumps(corpo["messages"])


async def test_so_vai_no_pedido_o_que_foi_configurado():
    servidor = Servidor(sse(*texto(0, "Oi.")), sse(*texto(0, "Oi.")))
    await coletar(provedor(servidor), OLA)
    assert "output_config" not in servidor.corpos[0]
    assert "temperature" not in servidor.corpos[0]

    await coletar(provedor(servidor, effort="low", extra_body={"max_tokens": 512}), OLA)
    assert servidor.corpos[1]["output_config"] == {"effort": "low"}
    assert servidor.corpos[1]["max_tokens"] == 512


def test_chamada_e_resultado_viram_blocos_e_os_papeis_alternam():
    conversa = Conversation()
    conversa.add_user("timer de dez minutos")
    conversa.add_tool_call("criar_timer", {"segundos": 600}, "toolu_1")
    conversa.add_tool_result("criar_timer", "Timer de 10 minutos.", "toolu_1")
    conversa.add_assistant("Timer de 10 minutos.")
    conversa.add_user("e que horas sao?")

    sistema, mensagens = _converter(conversa.prompt())
    assert sistema
    assert [m["role"] for m in mensagens] == ["user", "assistant", "user", "assistant", "user"]
    assert mensagens[1]["content"] == [
        {"type": "tool_use", "id": "toolu_1", "name": "criar_timer", "input": {"segundos": 600}}
    ]
    resultado = mensagens[2]["content"][0]
    assert resultado["type"] == "tool_result" and resultado["tool_use_id"] == "toolu_1"


def test_resultado_e_pergunta_seguinte_se_fundem_numa_mensagem_so():
    """Depois de uma busca que falhou sem resposta do modelo, o resultado
    (`user`) fica vizinho da pergunta seguinte (`user`). A API recusa dois
    papeis iguais em sequencia."""
    historia = [
        Message(role="user", content="quem ganhou?"),
        Message(
            role="assistant",
            content="",
            tool_calls=[{"id": "t1", "function": {"name": "buscar_na_internet", "arguments": {"consulta": "x"}}}],
        ),
        Message(role="tool", content="buscar_na_internet: falhou", tool_call_id="t1"),
        Message(role="user", content="deixa pra la"),
    ]
    _, mensagens = _converter(historia)
    assert [m["role"] for m in mensagens] == ["user", "assistant", "user"]
    assert [b["type"] for b in mensagens[2]["content"]] == ["tool_result", "text"]
    # Mensagem que so pede ferramenta nao leva bloco de texto vazio.
    assert [b["type"] for b in mensagens[1]["content"]] == ["tool_use"]


# ---------- o que entra ----------


async def test_o_texto_chega_em_pedacos():
    servidor = Servidor(sse(*texto(0, "Sao ", "tres ", "horas.")))
    deltas = await coletar(provedor(servidor), OLA)
    assert "".join(d.text for d in deltas) == "Sao tres horas."


async def test_raciocinio_nunca_vira_fala():
    servidor = Servidor(sse(*pensamento(0, "Okay, the user is asking..."), *texto(1, "Oi.")))
    deltas = await coletar(provedor(servidor), OLA)
    assert [d.text for d in deltas] == ["Oi."]


async def test_a_chamada_de_ferramenta_junta_os_pedacos_de_json():
    servidor = Servidor(sse(*ferramenta(0, "toolu_9", "criar_timer", '{"segun', 'dos": 600}')))
    (delta,) = await coletar(provedor(servidor), OLA, [TIMER])
    assert (delta.tool_name, delta.tool_args, delta.tool_call_id) == (
        "criar_timer",
        {"segundos": 600},
        "toolu_9",
    )


async def test_ferramenta_sem_argumento_chega_com_texto_vazio():
    servidor = Servidor(sse(*ferramenta(0, "toolu_2", "listar_agendamentos")))
    (delta,) = await coletar(provedor(servidor), OLA, [LISTAR])
    assert delta.tool_args == {}


async def test_texto_antes_da_ferramenta_sai_antes_e_a_chamada_por_ultimo():
    servidor = Servidor(
        sse(*texto(0, "Um instante."), *ferramenta(1, "toolu_3", "criar_timer", '{"segundos": 60}'))
    )
    deltas = await coletar(provedor(servidor), OLA, [TIMER])
    assert deltas[0].text == "Um instante."
    assert deltas[-1].tool_name == "criar_timer"


async def test_duas_ferramentas_de_uma_vez_so_a_primeira_e_entregue():
    servidor = Servidor(
        sse(
            *ferramenta(0, "a", "criar_timer", '{"segundos": 60}'),
            *ferramenta(1, "b", "listar_agendamentos"),
        )
    )
    deltas = await coletar(provedor(servidor), OLA, [TIMER, LISTAR])
    assert [d.tool_call_id for d in deltas] == ["a"]


# ---------- o que da errado ----------


async def test_erro_http_guarda_o_status_e_nao_vaza_a_chave():
    corpo = json.dumps({"type": "error", "error": {"type": "authentication_error", "message": f"invalid x-api-key {CHAVE}"}})
    servidor = Servidor(httpx.Response(401, content=corpo.encode()))
    with pytest.raises(ErroHTTP) as erro:
        await coletar(provedor(servidor), OLA)
    assert erro.value.status == 401
    assert CHAVE not in str(erro.value)


async def test_erro_no_meio_do_fluxo_levanta():
    servidor = Servidor(
        sse(*texto(0, "Sao"), {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}, fim=False)
    )
    with pytest.raises(RuntimeError, match="erro no fluxo"):
        await coletar(provedor(servidor), OLA)


async def test_fluxo_cortado_sem_message_stop_levanta():
    servidor = Servidor(sse(*ferramenta(0, "toolu_5", "criar_timer", '{"segun'), fim=False))
    with pytest.raises(RuntimeError, match="antes do fim"):
        await coletar(provedor(servidor), OLA, [TIMER])


async def test_argumentos_pela_metade_nao_viram_chamada():
    servidor = Servidor(sse(*ferramenta(0, "toolu_6", "criar_timer", '{"segun')))
    with pytest.raises(ValueError, match="argumentos invalidos"):
        await coletar(provedor(servidor), OLA, [TIMER])


# ---------- a montagem ----------


def test_build_llm_monta_o_provedor_e_descreve_sem_a_chave():
    from gateway.main import build_llm, descrever_llm

    c = LLMConfig(
        provider="anthropic",
        model="claude-haiku-5-5",
        base_url=None,
        api_key=CHAVE,
        reasoning_effort="low",
        temperature=None,
        extra_body={},
    )
    assert isinstance(build_llm(c, None), AnthropicProvider)
    descricao = descrever_llm(c)
    assert descricao == "anthropic:claude-haiku-5-5@api.anthropic.com"
    assert CHAVE not in descricao


def test_sem_chave_o_gateway_diz_o_que_falta():
    from gateway.main import build_llm

    c = LLMConfig("anthropic", "claude-haiku-5-5", None, None, None, None, {})
    with pytest.raises(ValueError, match="LLM_API_KEY"):
        build_llm(c, None)


# ---------- a espera ----------


async def test_o_uso_e_o_tempo_pensando_chegam_a_quem_mede():
    inicio = {"type": "message_start", "message": {"usage": {
        "input_tokens": 20, "cache_read_input_tokens": 5000, "cache_creation_input_tokens": 0, "output_tokens": 1}}}
    fim = {"type": "message_delta", "delta": {}, "usage": {"output_tokens": 42}}
    deltas = await coletar(provedor(Servidor(sse(inicio, *pensamento(0, "hm"), *texto(1, "Oi."), fim))), OLA)
    assert [d.text for d in deltas] == ["Oi.", None]
    uso = deltas[-1].uso
    assert (uso["entrada"], uso["cache_lido"], uso["saida"]) == (5020, 5000, 42)
    assert uso["pensou_ms"] >= 1


async def test_aquecer_manda_o_mesmo_prefixo_e_nao_gera_resposta():
    servidor = Servidor(httpx.Response(200, json={}), sse(*texto(0, "Oi.")))
    p = provedor(servidor, effort="low")
    await p.aquecer(OLA, [TIMER])
    await coletar(p, OLA, [TIMER])
    quente, real = servidor.corpos
    assert quente["max_tokens"] == 0 and "stream" not in quente
    # Um byte diferente aqui e o cache guardado nao serve para o pedido de verdade.
    for campo in ("model", "system", "tools", "output_config"):
        assert quente[campo] == real[campo]


async def test_aquecer_nao_repete_logo_depois_nem_antes_de_saber_o_que_aquecer():
    servidor = Servidor(httpx.Response(200, json={}))
    p = provedor(servidor)
    await p.aquecer()
    assert servidor.corpos == []
    await p.aquecer(OLA, [])
    await p.aquecer()
    assert len(servidor.corpos) == 1


async def test_aquecimento_recusado_nao_levanta_nem_insiste():
    servidor = Servidor(httpx.Response(400, text="max_tokens: must be >= 1"))
    p = provedor(servidor)
    await p.aquecer(OLA, [])
    p._usado_em = float("-inf")
    await p.aquecer()
    assert len(servidor.corpos) == 1


@pytest.mark.parametrize("modelo, configurado, vai", [
    ("claude-haiku-5-5", None, "low"),
    ("claude-haiku-5-5", "medium", "medium"),
    ("claude-haiku-4-5", None, None),
])
def test_o_haiku_que_pensa_por_padrao_pensa_pouco(modelo, configurado, vai):
    from gateway.main import _esforco

    c = LLMConfig(provider="anthropic", model=modelo, base_url=None, api_key=CHAVE,
                  reasoning_effort=configurado, temperature=None, extra_body={})
    assert _esforco(c) == vai
