"""O ouvido que o gateway empresta ao cliente web (`gateway/stt/ouvido.py` e `/stt`).

O faster-whisper não entra aqui: não está instalado no CI, e o que importa é o
que cerca a transcrição. Quem pode mandar áudio, o que volta quando não havia
fala (texto vazio, não erro), o 503 que a página lê como "use o reconhecimento
do navegador", e o filtro das frases que o Whisper inventa no silêncio.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import gateway.main as main
from gateway.stt.ouvido import AUDIO_MAX, OuvidoDoServidor, OuvidoIndisponivel, limpar


class WhisperFalso:
    """Tem a forma do `WhisperModel.transcribe`."""

    def __init__(self, *textos: str, erro: Exception | None = None) -> None:
        self._textos, self._erro = textos, erro
        self.opcoes: dict = {}

    def transcribe(self, audio, **opcoes):
        self.opcoes = opcoes
        if self._erro:
            raise self._erro
        return (SimpleNamespace(text=t) for t in self._textos), SimpleNamespace(duration=2.0)


def ouvido_falso(monkeypatch, modelo=None, erro: Exception | None = None):
    o = OuvidoDoServidor("small", Path("/nao/existe"))
    cargas: list[int] = []

    def carregar():
        cargas.append(1)
        if erro:
            raise erro
        return modelo or WhisperFalso(" Que horas ", " são? ")

    monkeypatch.setattr(o, "_carregar", carregar)
    # O PyAV nao esta no CI: o decodificador vira um vetor de um segundo.
    monkeypatch.setattr(
        "gateway.stt.ouvido.decodificar", lambda audio: __import__("numpy").zeros(16000, dtype="float32")
    )
    return o, cargas


@pytest.mark.parametrize(
    "bruto, limpo",
    [
        ("  Que horas   são? ", "Que horas são?"),
        ("Legendas pela comunidade Amara.org", ""),
        ("Obrigado por assistir!", ""),
        ("", ""),
        # Numa fala longa de verdade a frase pode aparecer, e ai nao e invencao.
        (
            "Escreve um final para o video dizendo obrigado por assistir e ate a proxima semana",
            "Escreve um final para o video dizendo obrigado por assistir e ate a proxima semana",
        ),
    ],
)
def test_limpar(bruto, limpo):
    assert limpar(bruto) == limpo


async def test_junta_os_segmentos_e_pede_portugues_com_filtro_de_voz(monkeypatch):
    modelo = WhisperFalso(" Que horas ", " são? ")
    o, _ = ouvido_falso(monkeypatch, modelo)
    assert await o.texto(b"audio") == "Que horas são?"
    assert modelo.opcoes["language"] == "pt"
    assert modelo.opcoes["vad_filter"] is True
    assert modelo.opcoes["initial_prompt"] is None  # sem vocabulario configurado, nada vai


async def test_na_duvida_ele_tenta_de_novo_uma_vez_e_nao_cinco(monkeypatch):
    modelo = WhisperFalso("oi")
    o, _ = ouvido_falso(monkeypatch, modelo)
    await o.texto(b"audio")
    assert modelo.opcoes["temperature"] == (0.0, 0.4) and modelo.opcoes["best_of"] == 1
    assert o.ultima == {"audio_s": 2.0}


async def test_preparar_so_carrega_o_que_ja_esta_em_disco(monkeypatch, tmp_path):
    o, cargas = ouvido_falso(monkeypatch)
    await o.preparar()
    assert cargas == []  # subir o servidor nao dispara download
    (tmp_path / "modelo").mkdir()
    o._dir = tmp_path
    await o.preparar()
    await o.texto(b"a")
    assert len(cargas) == 1


async def test_o_vocabulario_vai_como_contexto_para_o_modelo(monkeypatch):
    modelo = WhisperFalso("Toca Djavan.")
    o, _ = ouvido_falso(monkeypatch, modelo)
    o._vocabulario = "Djavan, Spotify."
    await o.texto(b"audio")
    assert modelo.opcoes["initial_prompt"] == "Djavan, Spotify."


async def test_silencio_devolve_vazio_e_nao_erro(monkeypatch):
    o, cargas = ouvido_falso(monkeypatch, WhisperFalso())
    assert await o.texto(b"audio") == ""
    assert await o.texto(b"") == "" and len(cargas) == 1  # corpo vazio nem carrega o modelo de novo


async def test_gravacao_curta_demais_nem_chega_ao_modelo(monkeypatch):
    modelo = WhisperFalso("inventado")
    o, _ = ouvido_falso(monkeypatch, modelo)
    monkeypatch.setattr("gateway.stt.ouvido.decodificar", lambda a: __import__("numpy").zeros(800, dtype="float32"))
    assert await o.texto(b"clique") == "" and modelo.opcoes == {}


async def test_carrega_o_modelo_uma_vez(monkeypatch):
    o, cargas = ouvido_falso(monkeypatch)
    await o.texto(b"a")
    await o.texto(b"b")
    assert len(cargas) == 1


async def test_falha_ao_carregar_nao_e_tentada_a_cada_fala(monkeypatch):
    o, cargas = ouvido_falso(monkeypatch, erro=OuvidoIndisponivel("sem rede"))
    for _ in range(3):
        with pytest.raises(OuvidoIndisponivel, match="sem rede"):
            await o.texto(b"a")
    assert len(cargas) == 1


async def test_arquivo_que_nao_e_audio_vira_erro_de_pedido_e_nao_desliga_o_ouvido(monkeypatch):
    o, _ = ouvido_falso(monkeypatch)

    def ilegivel(audio):
        raise RuntimeError("Invalid data found when processing input")

    monkeypatch.setattr("gateway.stt.ouvido.decodificar", ilegivel)
    with pytest.raises(ValueError):
        await o.texto(b"lixo")
    assert o._erro is None  # um arquivo ruim nao condena os proximos


async def test_audio_grande_demais_e_recusado(monkeypatch):
    o, cargas = ouvido_falso(monkeypatch)
    with pytest.raises(ValueError, match="grande"):
        await o.texto(b"x" * (AUDIO_MAX + 1))
    assert not cargas


# ---------- o endpoint ----------


@pytest.fixture
def cliente(monkeypatch):
    o, _ = ouvido_falso(monkeypatch)
    monkeypatch.setattr(main, "ouvido", o)
    return TestClient(main.app)


TOKEN = {"X-Device-Token": main.config.device_token, "Content-Type": "audio/mp4"}


def test_stt_devolve_o_texto_para_quem_tem_o_token(cliente):
    r = cliente.post("/stt", content=b"audio", headers=TOKEN)
    assert r.status_code == 200 and r.json() == {"text": "Que horas são?"}


@pytest.mark.parametrize("cabecalho", [{}, {"X-Device-Token": "errado"}])
def test_stt_sem_token_ou_com_token_errado_e_401(cliente, cabecalho):
    assert cliente.post("/stt", content=b"audio", headers=cabecalho).status_code == 401


def test_stt_sem_ouvido_responde_503(monkeypatch):
    monkeypatch.setattr(main, "ouvido", None)
    assert TestClient(main.app).post("/stt", content=b"a", headers=TOKEN).status_code == 503

    o, _ = ouvido_falso(monkeypatch, erro=OuvidoIndisponivel("sem rede"))
    monkeypatch.setattr(main, "ouvido", o)
    assert TestClient(main.app).post("/stt", content=b"a", headers=TOKEN).status_code == 503


def test_stt_recusa_corpo_enorme_pelo_tamanho_declarado(cliente):
    r = cliente.post("/stt", content=b"x" * (AUDIO_MAX + 10), headers=TOKEN)
    assert r.status_code == 413


def test_stt_arquivo_ilegivel_e_400(monkeypatch):
    o, _ = ouvido_falso(monkeypatch)
    monkeypatch.setattr(main, "ouvido", o)

    def ilegivel(audio):
        raise RuntimeError("Invalid data")

    monkeypatch.setattr("gateway.stt.ouvido.decodificar", ilegivel)
    assert TestClient(main.app).post("/stt", content=b"lixo", headers=TOKEN).status_code == 400


def test_a_pagina_grava_e_manda_ao_gateway_e_guarda_o_navegador_de_reserva():
    pagina = (main.WEB / "index.html").read_text(encoding="utf-8")
    assert 'fetch("/stt"' in pagina and "MediaRecorder" in pagina
    assert "ouvirPeloNavegador" in pagina
    # Soltar o microfone antes de tocar a resposta: e o que mantem o som no
    # alto-falante do iPhone.
    assert "getTracks().forEach((t) => t.stop())" in pagina
