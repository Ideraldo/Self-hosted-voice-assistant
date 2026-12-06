"""A bancada de LLM (`lab/run_llm.py`): a régua, não os modelos.

Uma bancada que pontua errado escolhe o modelo errado com toda a confiança, e
este projeto já passou por isso duas vezes (o WER dos números, o diagnóstico do
fine-tune). Aqui o "modelo" é falso e o que se testa é a conta.
"""

from __future__ import annotations

import pytest

from gateway.llm.base import Delta
from gateway.tools import DEVICE_TOOLS, SEARCH_TOOLS, SPOTIFY_TOOLS
from lab.run_llm import CASOS, PROVEDORES, Caso, Rodada, avaliar, construir, resumir, rodar, tabela

TOOLS = DEVICE_TOOLS + SPOTIFY_TOOLS + SEARCH_TOOLS


class Falso:
    """Devolve sempre os mesmos deltas, ou levanta."""

    def __init__(self, *deltas: Delta, erro: Exception | None = None) -> None:
        self._deltas, self._erro = deltas, erro

    async def respond(self, history, tools):
        if self._erro:
            raise self._erro
        for d in self._deltas:
            yield d


def test_todo_caso_aponta_para_uma_ferramenta_que_existe():
    nomes = {t.name for t in TOOLS}
    for caso in CASOS:
        assert caso.ferramenta is None or caso.ferramenta in nomes, caso.frase


def test_ha_casos_de_conversa_e_nao_so_de_ferramenta():
    # A D19 foi um modelo que so sabia chamar ferramenta.
    assert sum(1 for c in CASOS if c.ferramenta is None) >= 3


TIMER = Caso("timer", "criar_timer", lambda a: a.get("segundos") == 600)
CONVERSA = Caso("capital", None)


@pytest.mark.parametrize(
    "caso, rodada, esperado",
    [
        (TIMER, Rodada(ferramenta="criar_timer", args={"segundos": 600}), (True, True)),
        (TIMER, Rodada(ferramenta="criar_timer", args={"segundos": 10}), (True, False)),
        (TIMER, Rodada(ferramenta="criar_alarme", args={"segundos": 600}), (False, False)),
        # Narrar a acao sem chamar a ferramenta e o pior erro que ha.
        (TIMER, Rodada(texto="Timer marcado."), (False, False)),
        (CONVERSA, Rodada(texto="Canberra."), (True, True)),
        (CONVERSA, Rodada(ferramenta="buscar_na_internet", args={"consulta": "x"}), (False, False)),
        (CONVERSA, Rodada(texto="  "), (False, False)),
        (CONVERSA, Rodada(texto="Canberra.", erro="boom"), (False, False)),
    ],
)
def test_avaliar(caso, rodada, esperado):
    assert avaliar(caso, rodada) == esperado


async def test_rodar_para_na_ferramenta_e_marca_o_primeiro_instante():
    llm = Falso(Delta(text="Um instante."), Delta(tool_name="criar_timer", tool_args={"segundos": 600}))
    rodada = await rodar(llm, TIMER, TOOLS)
    assert rodada.ferramenta == "criar_timer" and rodada.args == {"segundos": 600}
    assert rodada.primeiro is not None and rodada.primeiro <= rodada.total
    assert rodada.erro is None


async def test_modelo_que_falha_vira_erro_contado_e_nao_derruba_a_bancada():
    rodada = await rodar(Falso(erro=RuntimeError("HTTP 500")), TIMER, TOOLS)
    assert "HTTP 500" in rodada.erro and rodada.primeiro is None
    resumo = resumir([(TIMER, rodada)])
    assert resumo["erros"] == 1 and resumo["ferramenta"] == (0, 1) and resumo["mediana"] is None


def test_resumo_separa_acao_de_conversa():
    resultados = [
        (TIMER, Rodada(ferramenta="criar_timer", args={"segundos": 600}, primeiro=0.5)),
        (TIMER, Rodada(ferramenta="criar_timer", args={"segundos": 1}, primeiro=0.7)),
        (CONVERSA, Rodada(texto="Canberra.", primeiro=0.9)),
    ]
    resumo = resumir(resultados)
    assert resumo["ferramenta"] == (2, 2)
    assert resumo["argumentos"] == (1, 2)
    assert resumo["conversa"] == (1, 1)
    assert resumo["mediana"] == 0.7
    assert "2/2 (100%)" in tabela({"m": resumo}) and "1/2 (50%)" in tabela({"m": resumo})


def test_construir_recusa_sem_chave_e_aceita_id_com_dois_pontos(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
        construir("anthropic:claude-haiku-5-5", 10, None)
    with pytest.raises(SystemExit, match="provedor:id"):
        construir("inventado:modelo", 10, None)
    assert "ollama" in PROVEDORES
    construir("ollama:qwen3:8b", 10, None)  # o id tem `:` e nao pode ser cortado
