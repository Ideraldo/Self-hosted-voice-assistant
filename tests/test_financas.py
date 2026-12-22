"""As perguntas ao Rui Finance, contra um servidor de mentira.

Os números são inventados. O que se testa é o que sairia errado em voz alta sem
ninguém perceber: soma, período, compra que cai na fatura seguinte, e a garantia
de que nenhuma pergunta grava nada.
"""

from __future__ import annotations

from datetime import date

import pytest

from gateway.tools.financas import (
    FINANCAS_TOOL_NAMES,
    Financas,
    PeriodoInvalido,
    executar_financas,
    falar_valor,
    resolver_dias,
    resolver_mes,
)
from gateway.tools.mcp_client import McpNaoAutorizado, McpNaoEnviado, ToolResult

HOJE = date(2026, 12, 22)  # terça


def gasto(i, data, local, valor, categoria=None, competencia=None, parcela=None):
    return {
        "id": str(i), "data": data, "competencia": f"{(competencia or data)[:7]}-01",
        "local": local, "valor": valor, "categoria": categoria,
        "metodoPagamento": "Cartao", "parcela": parcela,
    }


GASTOS = [
    gasto(1, "2026-12-28", "Loja", 100, "Casa", parcela="3/10"),
    gasto(2, "2026-12-22", "Uber", 23.4, "Transporte", competencia="2027-01"),
    gasto(3, "2026-12-21", "Pão de Açúcar", 150.55, "Mercado"),
    gasto(4, "2026-12-10", "Mercado Livre", 80, "Compras"),
    gasto(5, "2026-12-05", "Assaí", 300.45, "Mercado"),
    gasto(6, "2026-12-04", "Uber Eats", 50, "Restaurantes"),
    gasto(7, "2026-11-15", "Uber", 40, "Transporte"),
]

RESUMO = {
    "hasBudget": True, "baseBudget": 3000, "effectiveBudget": 3240.5,
    "projection": {
        "spent": 1200, "remainingBudget": 2040.5, "remainingSpendable": 1040.5,
        "projectedTotalSpend": 2100, "knownFutureCommitted": 100,
        "paceStatus": "dentro do ritmo", "daysElapsed": 22, "daysInMonth": 31,
    },
    "sources": [{"name": "VR", "spent": 400, "remaining": 200}],
    "investment": {
        "monthlyGoal": 1000, "investedThisMonth": 500,
        "caixinhas": [{"name": "Viagem", "monthInvested": 500, "accumulated": 2500}],
    },
    "spendingGoals": [{"name": "Lanches", "spent": 250, "limit": 200, "remaining": -50}],
}


class ServidorFalso:
    def __init__(self, gastos=GASTOS, erro=None) -> None:
        self.gastos, self.erro, self.chamadas = gastos, erro, []

    async def call_tool(self, nome, args=None):
        self.chamadas.append((nome, args))
        if self.erro:
            raise self.erro
        if nome == "resumo_do_mes":
            return ToolResult("", RESUMO)
        achados = [
            g for g in self.gastos
            if g["competencia"][:7] == args["mes"]
            and args.get("valor_min", -1e9) <= g["valor"] <= args.get("valor_max", 1e9)
        ]
        return ToolResult("", {"gastos": achados[: args["limite"]]})


@pytest.fixture
def servidor():
    return ServidorFalso()


def perguntar(servidor, nome="consultar_gastos", **args):
    f = Financas(servidor)
    f.hoje = lambda: HOJE
    return executar_financas(f, nome, args)


class TestPeriodo:
    @pytest.mark.parametrize(
        ("dito", "mes"),
        [
            (None, "2026-12"), ("este mês", "2026-12"), ("neste mes", "2026-12"),
            ("mês passado", "2026-11"), ("retrasado", "2026-10"), ("novembro", "2026-11"),
            ("Março", "2026-03"), ("março de 2025", "2025-03"), ("2026-07", "2026-07"),
            ("mês que vem", "2027-01"),
        ],
    )
    def test_mes(self, dito, mes):
        assert resolver_mes(dito, HOJE) == mes

    def test_mes_sem_ano_e_o_que_ja_passou(self):
        assert resolver_mes("dezembro", date(2027, 1, 3)) == "2026-12"
        assert resolver_mes("mes passado", date(2027, 1, 3)) == "2026-12"

    @pytest.mark.parametrize("dito", ["quando der", "2026-13", "ano passado", "últimos 3 meses"])
    def test_o_que_nao_entende_nao_vira_mes_atual(self, dito):
        with pytest.raises(PeriodoInvalido):
            resolver_mes(dito, HOJE)

    def test_dias(self):
        assert resolver_dias("ontem", HOJE)[:2] == (date(2026, 12, 21), date(2026, 12, 21))
        assert resolver_dias("esta semana", HOJE)[:2] == (date(2026, 12, 21), HOJE)
        assert resolver_dias("semana passada", HOJE)[:2] == (date(2026, 12, 14), date(2026, 12, 20))
        assert resolver_dias("últimos 30 dias", HOJE)[0] == date(2026, 11, 23)
        assert resolver_dias("mês passado", HOJE) is None


class TestValor:
    @pytest.mark.parametrize(
        ("valor", "fala"),
        [
            (87.5, "oitenta e oito reais"), (4.9, "quatro reais e noventa centavos"),
            (0, "zero reais"), (-50, "menos cinquenta reais"), (None, "valor desconhecido"),
        ],
    )
    def test_em_palavras(self, valor, fala):
        assert falar_valor(valor) == fala


class TestGastos:
    async def test_categoria_ganha_de_lugar_e_a_soma_e_do_codigo(self, servidor):
        r = await perguntar(servidor, busca="mercado")
        # 150,55 + 300,45, sem o Mercado Livre
        assert "quatrocentos e cinquenta e um reais no total, em 2 lancamento" in r
        assert "Mercado Livre" not in r

    async def test_lugar_sem_acento_e_junto(self, servidor):
        assert "Assaí" in await perguntar(servidor, busca="assai")
        assert "Uber Eats" in await perguntar(servidor, busca="ubereats")

    async def test_hoje_acha_o_que_caiu_na_fatura_seguinte(self, servidor):
        r = await perguntar(servidor, periodo="hoje")
        assert "Uber: vinte e tres reais" in r.replace("três", "tres")

    async def test_parcela_futura_e_avisada_e_nao_e_o_ultimo_gasto(self, servidor):
        r = await perguntar(servidor)
        assert "cem reais sao parcelas" in r
        assert "- Loja" not in r
        assert "- Loja" in await perguntar(servidor, ordem="maiores")

    async def test_sem_resultado_diz_o_que_existe(self, servidor):
        r = await perguntar(servidor, busca="farmacia")
        assert r.startswith("Nenhum gasto de farmacia") and "Mercado" in r

    async def test_mes_com_mais_de_cem_gastos_soma_tudo(self):
        muitos = [gasto(i, "2026-12-03", "X", 10 if i % 2 else 70) for i in range(180)]
        r = await perguntar(ServidorFalso(muitos))
        assert "em 180 lancamento" in r and "ATENCAO" not in r

    async def test_soma_incompleta_e_confessada(self):
        r = await perguntar(ServidorFalso([gasto(i, "2026-12-03", "X", 10) for i in range(150)]))
        assert "ATENCAO" in r


class TestResumo:
    async def test_conteudo(self, servidor):
        r = await perguntar(servidor, "resumo_das_financas")
        assert "Livre para gastar, ja separando a meta de investimento: mil e quarenta" in r
        assert "VR: gastou quatrocentos reais, resta duzentos reais." in r
        assert "passou cinquenta reais" in r
        assert "R$" not in r

    async def test_mes_fechado_nao_fala_de_ritmo(self, servidor):
        r = await perguntar(servidor, "resumo_das_financas", mes="mes passado")
        assert "Projecao" not in r
        assert servidor.chamadas == [("resumo_do_mes", {"mes": "2026-11"})]


class TestFalhas:
    @pytest.mark.parametrize(
        ("erro", "frase"),
        [(McpNaoAutorizado("x"), "autorizacao"), (McpNaoEnviado("x"), "nao consegui falar")],
    )
    async def test_vira_frase(self, erro, frase):
        r = await perguntar(ServidorFalso(erro=erro))
        assert r.startswith("falhou") and frase in r

    async def test_formato_desconhecido(self):
        r = await perguntar(ServidorFalso([{"id": "1", "competencia": "2026-12-01", "valor": 1}]))
        assert r.startswith("falhou")

    async def test_nenhuma_escrita_sai_daqui(self, servidor):
        with pytest.raises(ValueError):
            await Financas(servidor)._ler("lancar_gasto", {})
        assert servidor.chamadas == []


async def test_a_conversa_inteira(servidor):
    from gateway.api.session import Session
    from gateway.llm.base import Delta
    from tests.test_session_protocol import FakeDeviceSocket

    rodadas = []

    class LLM:
        async def respond(self, history, tools):
            rodadas.append((list(history), {t.name for t in tools}))
            if len(rodadas) == 1:
                yield Delta(tool_name="resumo_das_financas", tool_args={})
                return
            yield Delta(text="Você ainda pode gastar mil e quarenta reais.")

    socket = FakeDeviceSocket(["quanto eu ainda posso gastar"])
    await Session(websocket=socket, llm=LLM(), expected_token="t", financas=Financas(servidor)).run()
    assert FINANCAS_TOOL_NAMES <= rodadas[0][1]
    assert any("Orcamento" in m.content for m in rodadas[1][0] if m.role == "tool")

    rodadas.clear()
    await Session(websocket=FakeDeviceSocket(["oi"]), llm=LLM(), expected_token="t").run()
    assert not FINANCAS_TOOL_NAMES & rodadas[0][1]
