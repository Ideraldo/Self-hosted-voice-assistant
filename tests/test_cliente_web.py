"""O cliente web: a página que o gateway serve, e a sessão sem ferramentas locais.

A página em si (microfone, voz, rosto) só se confere num navegador. O que dá
para fixar aqui é o contrato: ela é servida, fala o protocolo que o gateway
entende, e um cliente que declara não ter agendador não recebe timer nem
alarme para o modelo chamar.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from common.messages import SessionStart
from common.serialization import decode, encode
from gateway.api.session import Session
from gateway.llm.base import Delta
from gateway.tools import DEVICE_TOOLS


class LLM:
    def __init__(self) -> None:
        self.ferramentas: list[str] = []

    async def respond(self, history, tools):
        self.ferramentas = [t.name for t in tools]
        yield Delta(text="Oi.")


class Socket:
    def __init__(self, *entradas: dict) -> None:
        self._entradas = [json.dumps(e) for e in entradas]
        self.textos: list[dict] = []
        self.fechado: int | None = None

    async def accept(self) -> None: ...

    async def receive_text(self) -> str:
        return self._entradas.pop(0)

    async def send_text(self, raw: str) -> None:
        self.textos.append(json.loads(raw))

    async def close(self, code: int = 1000) -> None:
        self.fechado = code


def sessao(*entradas: dict) -> tuple[Session, Socket]:
    socket = Socket(*entradas)
    return Session(websocket=socket, llm=LLM(), expected_token="t"), socket


LOCAIS = {t.name for t in DEVICE_TOOLS}


@pytest.mark.asyncio
async def test_cliente_sem_agendador_nao_recebe_timer_nem_alarme():
    s, socket = sessao({"type": "session_start", "device_id": "web-1", "token": "t", "local_tools": False})
    assert await s._authenticate()
    assert not LOCAIS & {t.name for t in s._tools}
    assert socket.textos[-1] == {"type": "state", "value": "idle"}


@pytest.mark.asyncio
async def test_o_aparelho_de_sempre_continua_com_todas():
    s, _ = sessao({"type": "session_start", "device_id": "pi", "token": "t"})
    assert await s._authenticate()
    assert LOCAIS <= {t.name for t in s._tools}


@pytest.mark.asyncio
async def test_token_errado_no_web_e_recusado_como_no_aparelho():
    s, socket = sessao({"type": "session_start", "device_id": "web-1", "token": "x", "local_tools": False})
    assert not await s._authenticate()
    assert socket.textos[-1]["type"] == "error" and socket.fechado == 1008


def test_o_campo_novo_nao_muda_o_que_o_aparelho_manda():
    # Quem nao preenche o opcional fala exatamente o protocolo antigo.
    assert "local_tools" not in json.loads(encode(SessionStart(device_id="pi", token="t")))
    assert decode('{"type":"session_start","device_id":"w","token":"t","local_tools":false}').local_tools is False


def test_a_pagina_e_servida_e_fala_o_protocolo():
    from gateway.main import app

    resposta = TestClient(app).get("/app")
    assert resposta.status_code == 200
    assert resposta.headers["content-type"].startswith("text/html")
    assert resposta.headers["cache-control"] == "no-store"
    pagina = resposta.text
    for trecho in ('"session_start"', '"utterance"', "local_tools: false", "/ws"):
        assert trecho in pagina, trecho


def test_a_tela_e_so_o_rosto():
    """Como uma Alexa: a conversa e por voz, e nada dela vai para a tela. O
    teclado so existe atras de `?teclado`, como ferramenta de teste."""
    from gateway.main import WEB

    pagina = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="conversa"' not in pagina
    assert '<form id="barra" autocomplete="off" hidden>' in pagina
    assert 'parametros.has("teclado")' in pagina
    assert "speechSynthesis" in pagina and "SpeechRecognition" in pagina


def test_a_pagina_nao_carrega_nada_de_fora():
    """Um arquivo so, sem CDN: o cliente tem que abrir com a internet ruim, e
    script de terceiro numa pagina que guarda o token e uma porta a mais."""
    from gateway.main import WEB

    pagina = (WEB / "index.html").read_text(encoding="utf-8")
    assert "http://" not in pagina and "https://" not in pagina.replace('"https:"', "")
    assert "innerHTML" not in pagina
