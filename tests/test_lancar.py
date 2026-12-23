"""Lançar gasto por voz contra um Rui Finance de mentira.

A pergunta de todo teste é a mesma: em que caminho ele grava? Só num: a frase foi
lida de volta e a resposta inteira foi um "sim".
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import pytest

from gateway.tools import lancar
from gateway.tools.lancar import Lancador
from gateway.tools.mcp_client import McpErroServidor, McpNaoEnviado, McpResultadoDesconhecido, ToolResult

CONTEXTO = {
    "metodosPagamento": [
        {"id": "m1", "nome": "Nubank"}, {"id": "m2", "nome": "Itaú Uniclass"},
        {"id": "m3", "nome": "Pix"}, {"id": "m4", "nome": "Itaú VR"},
    ],
    "categorias": [{"id": "c1", "name": "Restaurantes"}, {"id": "c2", "name": "Mercado"}],
}


class App:
    def __init__(self) -> None:
        self.gravados: list[dict] = []
        self.apagados: list[str] = []
        self.no_lancar = None

    async def call_tool(self, nome, args=None):
        if nome == "contexto":
            return ToolResult("", CONTEXTO)
        if nome == "buscar_gastos":
            return ToolResult("", {"gastos": [
                {"id": f"g{i}", "observacoes": g.get("observacoes")} for i, g in enumerate(self.gravados)]})
        if nome == "remover_gasto":
            self.apagados.append(args["id"])
            return ToolResult("ok", {})
        if self.no_lancar:
            r = self.no_lancar(args)
            if isinstance(r, Exception):
                raise r
            if r is not None:
                return r
        self.gravados.append(dict(args))
        return ToolResult("", {"lancado": True, "id": f"g{len(self.gravados) - 1}"})


@pytest.fixture
def app():
    return App()


@pytest.fixture
def l(app, tmp_path):
    x = Lancador(app, tmp_path / "diario.jsonl")
    x._hoje = lambda: date(2026, 12, 22)
    return x


async def dizer(l, frase, **args):
    """A frase da pessoa e, se ela não respondeu uma pendência, a proposta do modelo."""
    r = await l.ouvir(frase)
    return r if r is not None else await l.executar("propor_gasto", args)


async def test_o_caminho_inteiro(l, app, tmp_path):
    r = await dizer(l, "Ideraldinho, gastei 87,50 no Outback ontem no Nubank.",
                    valor=87.5, local="Outback", metodo="Nubank", data="ontem")
    assert r == ("Vou lançar oitenta e sete reais e cinquenta centavos em Outback, no Nubank, "
                 "ontem, segunda, dia vinte e um. Confirma?")
    assert l.perguntou and app.gravados == []
    r = await l.ouvir("Ideraldinho, confirma.")
    assert r.startswith("Lançado: oitenta e sete") and not l.perguntou
    g = app.gravados[0]
    assert (g["valor"], g["metodo_pagamento_id"], g["data"]) == (87.5, "m1", "2026-12-21")
    assert "Ideraldinho" in g["observacoes"]
    diario = (tmp_path / "diario.jsonl").read_text().splitlines()
    assert json.loads(diario[0])["id"] == "g0"
    assert await l.ouvir("sim") is None and len(app.gravados) == 1  # um sim so vale uma vez


@pytest.mark.parametrize("resposta", ["não", "cancela", "deixa pra lá"])
async def test_nao(l, app, resposta):
    await dizer(l, "gastei 50 no mercado no pix", valor=50, local="Mercado", metodo="pix")
    assert await l.ouvir(resposta) == "Tá, não fiz nada."
    assert await l.ouvir("sim") is None and app.gravados == []


@pytest.mark.parametrize("resposta", ["sim, mas foi sessenta", "acho que sim", "sim?", "que horas são", "é"])
async def test_so_um_sim_inteiro_grava(l, app, resposta):
    await dizer(l, "gastei 50 no mercado no pix", valor=50, local="Mercado", metodo="pix")
    assert await l.ouvir(resposta) is None
    assert await l.ouvir("sim") is None and app.gravados == []


async def test_correcao_usa_o_valor_novo(l, app):
    await dizer(l, "gastei 50 no mercado no pix", valor=50, local="Mercado", metodo="pix")
    r = await dizer(l, "não, foi 60 reais", valor=60, local="Mercado", metodo="pix")
    assert "sessenta reais" in r
    await l.ouvir("isso")
    assert app.gravados[0]["valor"] == 60


@pytest.mark.parametrize("valor", [15, 500, 0, -50, None, "cinquenta"])
async def test_valor_diferente_do_que_foi_dito_pergunta(l, app, valor):
    r = await dizer(l, "gastei 50 no mercado no pix", valor=valor, local="Mercado", metodo="pix")
    assert "Quanto foi?" in r and l.perguntou
    assert await l.ouvir("sim") is None and app.gravados == []


async def test_valor_inventado_sem_numero_na_fala(l):
    assert "Quanto foi?" in await dizer(l, "anota o mercado aí", valor=100, local="Mercado", metodo="pix")


async def test_metodo_nao_dito_pergunta_e_a_resposta_completa(l, app):
    r = await dizer(l, "gastei 50 no mercado", valor=50, local="Mercado")
    assert r == "Foi no Nubank, Itaú Uniclass, Pix ou Itaú VR?"
    r = await dizer(l, "no Nubank", valor=50, local="Mercado", metodo="Nubank")
    assert r.endswith("Confirma?")
    await l.ouvir("pode")
    assert app.gravados[0]["metodo_pagamento_id"] == "m1"


async def test_metodo_ambiguo_e_desconhecido(l):
    assert await dizer(l, "50 no mercado no itau", valor=50, local="M", metodo="cartão Itaú") == (
        "Foi no Itaú Uniclass ou Itaú VR?")
    assert "Não achei esse cartão" in await dizer(l, "50 no inter", valor=50, local="M", metodo="Inter")


async def test_metodo_padrao(app, tmp_path):
    l = Lancador(app, tmp_path / "d", metodo_padrao="nubank")
    assert "no Nubank" in await dizer(l, "gastei 50 no mercado", valor=50, local="Mercado")


async def test_valor_alto_exige_repetir(l, app):
    r = await dizer(l, "gastei 1200 na Kalunga no pix", valor=1200, local="Kalunga", metodo="pix")
    assert "repete" in r
    assert "Quanto foi?" in await l.ouvir("sim") and app.gravados == []
    assert (await l.ouvir("mil e duzentos")).startswith("Lançado")


async def test_valor_alto_com_outro_numero_nao_grava(l, app):
    await dizer(l, "gastei 1200 na Kalunga no pix", valor=1200, local="Kalunga", metodo="pix")
    assert await l.ouvir("dois mil") is None and app.gravados == []


@pytest.mark.parametrize(("data", "trecho"), [("semana passada", "Não entendi o dia"), ("amanhã", "ainda não chegou")])
async def test_dia_duvidoso(l, data, trecho):
    r = await dizer(l, "50 no mercado no pix", valor=50, local="M", metodo="pix", data=data)
    assert trecho in r


async def test_expira(l, app, monkeypatch):
    await dizer(l, "gastei 50 no mercado no pix", valor=50, local="Mercado", metodo="pix")
    agora = lancar.time.monotonic()
    monkeypatch.setattr(lancar.time, "monotonic", lambda: agora + 100)
    assert await l.ouvir("sim") is None and app.gravados == []


async def test_duplicado_pergunta_de_novo(l, app):
    app.no_lancar = lambda a: None if a.get("ignorar_duplicata") else ToolResult("", {"lancado": False})
    await dizer(l, "gastei 50 no mercado no pix", valor=50, local="Mercado", metodo="pix")
    assert "mesmo assim" in await l.ouvir("sim") and l.perguntou and app.gravados == []
    await l.ouvir("sim")
    assert len(app.gravados) == 1


class TestQuandoARedeCai:
    async def propor(self, l):
        await dizer(l, "gastei 50 no mercado no pix", valor=50, local="Mercado", metodo="pix")

    async def test_nao_saiu(self, l, app):
        app.no_lancar = lambda a: McpNaoEnviado("x")
        await self.propor(l)
        assert (await l.ouvir("sim")).endswith("Não lancei.")

    async def test_gravou_e_a_resposta_se_perdeu(self, l, app):
        def cai(a):
            app.gravados.append(dict(a))
            return McpResultadoDesconhecido("x")

        app.no_lancar = cai
        await self.propor(l)
        assert (await l.ouvir("sim")).startswith("Lançado") and len(app.gravados) == 1

    async def test_nao_sabe_e_diz_que_nao_sabe(self, l, app):
        app.no_lancar = lambda a: McpErroServidor("x", status=500)
        await self.propor(l)
        assert "não sei se lançou" in await l.ouvir("sim")

    async def test_o_app_recusou(self, l, app):
        app.no_lancar = lambda a: ToolResult("nao pode", erro=True)
        await self.propor(l)
        assert "recusou" in await l.ouvir("sim")


class TestDesfazer:
    async def test_apaga_so_com_sim_e_so_uma_vez(self, l, app):
        await dizer(l, "gastei 50 no mercado no pix", valor=50, local="Mercado", metodo="pix")
        await l.ouvir("sim")
        r = await l.executar("desfazer_ultimo_gasto", {})
        assert r.startswith("Vou apagar cinquenta reais") and app.apagados == []
        assert await l.ouvir("sim") == "Apagado." and app.apagados == ["g0"]
        assert "Não lancei nada" in await l.executar("desfazer_ultimo_gasto", {})

    async def test_nada_para_desfazer(self, l):
        assert "Não lancei nada" in await l.executar("desfazer_ultimo_gasto", {})


async def test_ferramenta_fora_da_lista_nao_sai(l):
    with pytest.raises(ValueError):
        await l._chamar("editar_gasto", {})


def test_marca_e_valor_sem_float_torto():
    assert Decimal(str(float(Decimal("87.10")))) == Decimal("87.1")


async def test_na_conversa_o_sim_nao_passa_pelo_modelo(l, app):
    from gateway.api.session import Session
    from gateway.llm.base import Delta
    from tests.test_session_protocol import FakeDeviceSocket

    chamadas = []

    class LLM:
        async def respond(self, history, tools):
            chamadas.append(history[-1].content)
            yield Delta(tool_name="propor_gasto",
                        tool_args={"valor": 50, "local": "Mercado", "metodo": "pix"})

    socket = FakeDeviceSocket(["gastei 50 no mercado no pix", "sim"])
    await Session(websocket=socket, llm=LLM(), expected_token="t", lancador=l).run()
    assert len(chamadas) == 1 and len(app.gravados) == 1
    repouso = [m for m in socket.textos if m["type"] == "state" and m["value"] == "idle"]
    assert repouso[1].get("expects_reply") is True and "expects_reply" not in repouso[2]
    falas = [m["text"] for m in socket.textos if m["type"] == "transcript" and m["role"] == "assistant" and m["final"]]
    assert falas[1].startswith("Lançado")


@pytest.mark.parametrize(("quem", "local", "tem"), [("caixinha", True, True), ("caixinha", False, False), ("pi", None, False)])
async def test_quem_ganha_as_ferramentas_da_placa(quem, local, tem):
    from gateway.api.session import Session
    from gateway.llm.base import Delta
    from tests.test_session_protocol import FakeDeviceSocket

    vistas = set()

    class LLM:
        async def respond(self, history, tools):
            nomes = [t.name for t in tools]
            assert len(nomes) == len(set(nomes))
            vistas.update(nomes)
            yield Delta(text="Oi.")

    socket = FakeDeviceSocket(["oi"])
    inicio = {"type": "session_start", "device_id": quem, "token": "t"}
    if local is not None:
        inicio["local_tools"] = local
    fila = next(v for v in vars(socket).values() if isinstance(v, list) and v and "session_start" in str(v[0]))
    fila[0] = {"text": json.dumps(inicio)}
    await Session(websocket=socket, llm=LLM(), expected_token="t").run()
    assert ("criar_lembrete" in vistas) is tem
    assert ("criar_timer" in vistas) is (local is not False)
