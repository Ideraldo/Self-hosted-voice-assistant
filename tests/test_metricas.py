"""As medidas da espera: o que é ligado a quê, e o que nunca vai para o disco."""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from gateway.api.session import Session
from gateway.llm.base import Delta
from gateway.metricas import Metricas, ler, resumo
from lab.run_conversa import SocketDeConversa


def ligada(tmp_path) -> tuple[Metricas, object]:
    m, arquivo = Metricas(), tmp_path / "metricas.jsonl"
    m.ligar(arquivo)
    return m, arquivo


def test_desligada_nao_escreve_e_disco_com_problema_nao_derruba(tmp_path):
    Metricas().gravar(espera_ms=1)
    m = Metricas()
    m.ligar(tmp_path / "nao" / "existe.jsonl")
    m.gravar(espera_ms=1)


def test_a_transcricao_so_casa_com_a_propria_frase(monkeypatch):
    m = Metricas()
    m.ouviu("Que horas são?", stt_ms=1400)
    assert m.do_ouvido("Que horas são?")["stt_ms"] == 1400
    assert m.do_ouvido("Que horas são?") == {}  # uma vez so
    m.ouviu("outra", stt_ms=1)
    assert m.do_ouvido("Que horas são?") == {}


def test_so_a_primeira_frase_conta_como_voz(tmp_path):
    m, arquivo = ligada(tmp_path)
    m.primeira_frase("Oi, gente!")
    m.sintetizou("Segunda.", 900)
    m.sintetizou("Oi, gente!", 230.4)
    m.sintetizou("Oi, gente!", 1)
    assert [json.loads(linha)["voz_ms"] for linha in arquivo.read_text().splitlines()] == [230]


def test_a_espera_vem_no_cabecalho_da_caixinha(tmp_path):
    m, arquivo = ligada(tmp_path)
    m.caixinha("wifi=-60dBm ram=80k falhas=0 cortadas=0 refeitos=0")
    m.caixinha("wifi=-60dBm refeitos=0 espera=3120")
    m.caixinha("espera=999999")  # lembrete, nao conversa
    assert [json.loads(linha)["espera_ms"] for linha in arquivo.read_text().splitlines()] == [3120]


def test_a_noite_na_bateria_entra_na_conta(tmp_path):
    m, arquivo = ligada(tmp_path)
    m.caixinha("wifi=-60dBm bat=85 sono=430:3")
    linhas = [json.loads(linha) for linha in arquivo.read_text().splitlines()]
    assert (linhas[0]["sono_min"], linhas[0]["sono_pct"]) == (430, 3)
    assert "dormiu 7.2 h na bateria e gastou 3%" in resumo(linhas)


async def test_o_turno_vira_uma_linha_sem_o_que_foi_dito(tmp_path, monkeypatch):
    m, arquivo = ligada(tmp_path)
    monkeypatch.setattr("gateway.api.session.metricas", m)

    class LLM:
        async def respond(self, history, tools):
            yield Delta(text="Pra que horas?")
            yield Delta(uso={"entrada": 5000, "cache_lido": 4900, "saida": 9})

    m.ouviu("me acorda amanhã", stt_ms=1300)
    socket = SocketDeConversa("t", ["me acorda amanhã"])
    await Session(websocket=socket, llm=LLM(), expected_token="t", reabrir_em_pergunta=3).run()
    bruto = arquivo.read_text()
    linha = json.loads(bruto)
    assert linha["stt_ms"] == 1300 and linha["cache_lido"] == 4900 and linha["perguntou"] is True
    assert "primeira_frase_ms" in linha and "rede_ms" in linha
    assert "acorda" not in bruto and "horas" not in bruto


def test_o_resumo_le_o_periodo_e_pula_linha_cortada(tmp_path):
    agora = datetime.now().astimezone()
    velha, nova = (agora - timedelta(days=9)).isoformat(), agora.isoformat()
    arquivo = tmp_path / "m.jsonl"
    arquivo.write_text("\n".join([
        json.dumps({"quando": velha, "primeira_frase_ms": 9000, "entrada": 1}),
        json.dumps({"quando": nova, "primeira_frase_ms": 800, "entrada": 1, "cache_lido": 1, "certeza": -0.3}),
        json.dumps({"quando": nova, "espera_ms": 2900}),
        '{"quando": "20',
    ]))
    texto = resumo(ler(arquivo, agora - timedelta(days=7)))
    assert "1 turnos" in texto and "2.90s" in texto and "9.00s" not in texto
    assert "cache do prompt em 1 de 1" in texto and "ouviu mal em 0 de 1" in texto
    assert "Nenhum turno" in resumo([])
