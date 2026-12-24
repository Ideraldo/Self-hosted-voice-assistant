"""Custo, limite, erro e painel: a conta certa, e nada do que foi dito no disco."""

from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from gateway import main as g
from gateway.api.session import SEM_VERBA, Session
from gateway.custos import LimiteDeGasto, custo_usd
from gateway.llm.anthropic import AnthropicProvider
from gateway.llm.base import Message
from gateway.metricas import Metricas, resumo
from gateway.painel import montar, senha_certa
from lab.avaliar import CASOS, Caso, conferir, conversar, ler_veredito, pior_que_antes
from lab.run_conversa import SocketDeConversa
from tests.test_llm_anthropic import Servidor, sse, texto

SENHA = "0123456789abcdef"
INICIO = {"type": "message_start", "message": {"usage": {
    "input_tokens": 100, "cache_read_input_tokens": 6000, "cache_creation_input_tokens": 0, "output_tokens": 1}}}
FIM = {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 20}}


@pytest.fixture
def m(tmp_path, monkeypatch):
    m = Metricas()
    m.ligar(tmp_path / "metricas.jsonl", fuso="America/Sao_Paulo", limite=0.5)
    monkeypatch.setattr("gateway.llm.anthropic.metricas", m)
    monkeypatch.setattr("gateway.api.session.metricas", m)
    return m


def linhas(m) -> list[dict]:
    return [json.loads(x) for x in m._arquivo.read_text().splitlines()] if m._arquivo.exists() else []


def haiku(*respostas) -> AnthropicProvider:
    return AnthropicProvider("claude-haiku-5-5", "chave", transport=httpx.MockTransport(Servidor(*respostas)))


def test_cada_tipo_de_token_tem_o_seu_preco():
    uso = {"entrada": 1_000_000, "cache_lido": 600_000, "cache_escrito": 300_000, "saida": 100_000}
    # 100 mil a 0,10 + 300 mil a 0,20 + 600 mil a 0,01 + 100 mil de saida a 0,50
    assert custo_usd("claude-haiku-5-5", uso) == pytest.approx(0.01 + 0.06 + 0.006 + 0.05)
    assert custo_usd("modelo-que-ninguem-viu", uso) is None  # desconhecido nao e de graca


async def test_o_pedido_vira_linha_com_custo_e_do_turno_certo(m):
    socket = SocketDeConversa("t", ["oi"])
    llm = haiku(sse(INICIO, *texto(0, "Fala!"), FIM))
    llm._aquece = False
    await Session(websocket=socket, llm=llm, expected_token="t").run()
    pedido = next(x for x in linhas(m) if x.get("motivo") == "conversa")
    turno = next(x for x in linhas(m) if x.get("tipo") == "turno")
    assert pedido["turno"] == turno["turno"]
    assert (pedido["entrada"], pedido["saida"], pedido["fim"]) == (6100, 20, "end_turn")
    assert pedido["usd"] == pytest.approx((100 * 0.10 + 6000 * 0.01 + 20 * 0.50) / 1e6)
    assert "Fala" not in m._arquivo.read_text()


async def test_o_aquecimento_que_ninguem_ouve_entra_na_conta(m):
    contas = {"input_tokens": 10, "cache_creation_input_tokens": 6000, "output_tokens": 0}
    await haiku(httpx.Response(200, json={"usage": contas})).aquecer([Message(role="system", content="s")], [])
    (linha,) = linhas(m)
    assert linha["motivo"] == "aquecer" and linha["turno"] is None
    assert linha["usd"] == pytest.approx((10 * 0.10 + 6000 * 0.20) / 1e6)


async def test_resposta_interrompida_tambem_e_cobrada(m):
    fluxo = haiku(sse(INICIO, *texto(0, "Era uma vez"), FIM)).respond([Message(role="user", content="oi")], [])
    await anext(fluxo)
    await fluxo.aclose()
    assert [(x["fim"], x["entrada"]) for x in linhas(m)] == [("interrompida", 6100)]


async def test_no_limite_o_pedido_nem_sai_e_ele_explica(m):
    m._gasto = 0.5
    servidor = Servidor()
    p = AnthropicProvider("claude-haiku-5-5", "chave", transport=httpx.MockTransport(servidor))
    with pytest.raises(LimiteDeGasto):
        await anext(p.respond([Message(role="user", content="oi")], []))
    socket = SocketDeConversa("t", ["oi"])
    await Session(websocket=socket, llm=p, expected_token="t", llm_retries=1).run()
    assert socket.respostas == [SEM_VERBA] and servidor.corpos == []
    assert [x["erro"] for x in linhas(m) if x.get("tipo") == "erro"] == ["LimiteDeGasto"]


def test_reiniciar_nao_zera_o_gasto_do_dia(m):
    m.llm("claude-haiku-5-5", "conversa", {"entrada": 6_000_000}, 10, None)
    outra = Metricas()
    outra.ligar(m._arquivo, fuso="America/Sao_Paulo", limite=0.5)
    assert outra.estourou()
    outra._dia = "2000-01-01"
    assert not outra.estourou()  # virou o dia


def test_o_erro_guarda_o_tipo_e_nunca_a_mensagem(m):
    m.erro("modelo", ValueError("a pessoa disse segredo"))
    assert "segredo" not in m._arquivo.read_text() and linhas(m)[0]["erro"] == "ValueError"


def test_bateria_vira_linha_so_quando_muda(m):
    for pct in (80, 80, 79):
        m.caixinha(f"wifi=-60dBm ram=80k falhas=2 cortadas=0 refeitos=0 bat={pct}")
    assert [(x["bateria"], x["wifi"], x["falhas"]) for x in linhas(m)] == [(80, -60, 2), (79, -60, 2)]


def test_o_painel_junta_o_turno_e_conta_o_historico_antigo(m):
    agora = datetime.now().astimezone()
    antigo = {"quando": agora.isoformat(), "primeira_frase_ms": 900, "entrada": 1000, "saida": 10}
    m._arquivo.write_text(json.dumps(antigo) + "\n")
    codigo = m.comecar_turno()
    m.llm("claude-haiku-5-5", "conversa", {"entrada": 1000, "saida": 10}, 5, codigo, prompt="abc1234")
    m.gravar(tipo="turno", turno=codigo, primeira_frase_ms=700, entrada=1000, saida=10)
    m.caixinha("espera=2500 bat=50")
    m.erro("voz", "falhou")
    d = montar(m._arquivo, 7, "America/Sao_Paulo", 0.5)
    um = (1000 * 0.10 + 10 * 0.50) / 1e6
    assert d["custo"]["periodo"] == pytest.approx(2 * um) and d["custo"]["hoje"] == pytest.approx(2 * um)
    assert len(d["custo"]["por_dia"]) == 7 and d["turnos"] == 2
    assert d["ultimos"][0]["espera_ms"] == 2500 and d["ultimos"][0]["usd"] == pytest.approx(um)
    assert d["versoes"][0]["prompt"] == "abc1234" and d["caixinha"]["bateria"] == 50
    assert d["erros"] == [{"onde": "voz", "erro": "falhou", "n": 1}]
    assert "custo: US$" in resumo(linhas(m)) and "erro em voz" in resumo(linhas(m))
    assert montar(m._arquivo.with_name("nao-existe"), 1, "America/Sao_Paulo", 0)["turnos"] == 0


def _basic(senha: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"eu:{senha}".encode()).decode()}


@pytest.mark.parametrize("configurada, enviada, status", [
    ("", SENHA, 404), ("curta", "curta", 404), (SENHA, "", 401), (SENHA, "errada", 401), (SENHA, SENHA, 200)])
def test_o_painel_exige_senha(monkeypatch, configurada, enviada, status):
    monkeypatch.setattr(g, "config", type("C", (), {
        "painel_senha": configurada, "timezone": "America/Sao_Paulo", "limite_diario_usd": 0.5})())
    cliente = TestClient(g.app)
    for caminho in ("/painel", "/painel/dados"):
        r = cliente.get(caminho, headers=_basic(enviada) if enviada else {})
        assert r.status_code == status
        if status == 200:
            assert r.headers["cache-control"] == "no-store" and "default-src 'none'" in r.headers["content-security-policy"]
    assert not senha_certa("Basic %%%", SENHA) and not senha_certa("Bearer x", SENHA)


# ---------- evals ----------


def test_a_conferencia_por_codigo():
    alarme = Caso("x", [], ferramenta="criar_alarme", argumento=r"7.*30")
    assert conferir(alarme, "Marcado.", [("criar_alarme", {"hora": 7, "minuto": 30})]) == []
    assert conferir(alarme, "Marcado.", [("criar_alarme", {"hora": 8, "minuto": 0})])
    assert conferir(alarme, "Marcado.", [])
    assert conferir(Caso("x", [], ferramenta=""), "Oi.", [("tocar_musica", {})])
    assert conferir(Caso("x", [], pergunta=True), "Tá bom.", []) == ["devia perguntar"]
    assert conferir(Caso("x", []), "", []) == ["sem resposta"]
    assert conferir(Caso("x", []), SEM_VERBA, []) == ["o modelo falhou"]  # pane nao passa


def test_o_veredito_do_juiz_so_vale_no_formato():
    assert ler_veredito('```json\n{"motivo": "ok", "passou": true}\n```') == (True, "ok")
    assert ler_veredito("passou sim") is None and ler_veredito('{"passou": "sim"}') is None


def test_um_a_menos_e_sorte_e_dois_e_piora():
    assert pior_que_antes({"a": [2, 3]}, {"a": [3, 3]}) == []
    assert pior_que_antes({"a": [1, 3], "novo": [0, 3]}, {"a": [3, 3]}) == ["a: 3/3 -> 1/3"]


async def test_a_avaliacao_nao_executa_ferramenta_de_verdade():
    from gateway.llm.base import Delta

    class LLM:
        async def respond(self, history, tools):
            if "Tocando" in history[-1].content or history[-1].role == "tool":
                yield Delta(text="Pronto.")
            else:
                yield Delta(tool_name="tocar_musica", tool_args={"consulta": "Evidências"}, tool_call_id="a")

    class Proibido:
        def __getattr__(self, nome):
            raise AssertionError(f"tocou no Spotify de verdade: {nome}")

    aparelho = await conversar(Caso("x", ["toca Evidências"]), {"llm": LLM(), "spotify": Proibido()})
    assert aparelho.pedidas == [("tocar_musica", {"consulta": "Evidências"})]
    assert aparelho.resposta == "Tocando Evidências."


def test_os_casos_tem_nome_unico():
    assert len({c.nome for c in CASOS}) == len(CASOS)
