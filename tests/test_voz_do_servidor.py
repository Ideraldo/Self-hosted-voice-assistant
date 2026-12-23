"""A voz que o gateway gera para o cliente web (`gateway/tts/voz.py` e `/tts`).

O Piper não entra nestes testes: ele não está instalado no CI, e o que importa
aqui é o que cerca a síntese. Quem pode pedir, o que acontece quando não há voz
(a página precisa de um 503 para cair na voz do navegador), e que uma falha ao
carregar não vira um download repetido a cada frase.
"""

from __future__ import annotations

import io
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import gateway.main as main
from gateway.tts.voz import CACHE_MAX, TEXTO_MAX, VozDoServidor, VozIndisponivel


class Pedaco:
    def __init__(self, n: int) -> None:
        self.audio_int16_bytes = b"\x00\x01" * n


class PiperFalso:
    """Tem a forma do `PiperVoice`: config.sample_rate e synthesize()."""

    class config:
        sample_rate = 22050

    def __init__(self) -> None:
        self.textos: list[str] = []

    def synthesize(self, texto: str):
        self.textos.append(texto)
        yield Pedaco(100)
        yield Pedaco(50)


def voz_falsa(monkeypatch, piper=None, erro: Exception | None = None) -> tuple[VozDoServidor, list[int]]:
    v = VozDoServidor("pt_BR-teste-medium", Path("/nao/existe"))
    cargas: list[int] = []

    def carregar():
        cargas.append(1)
        if erro:
            raise erro
        return piper or PiperFalso()

    monkeypatch.setattr(v, "_carregar", carregar)
    return v, cargas


async def test_devolve_um_wav_de_verdade(monkeypatch):
    v, _ = voz_falsa(monkeypatch)
    audio = await v.wav("Sao tres horas.")
    with wave.open(io.BytesIO(audio)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 22050)
        assert w.getnframes() == 150


async def test_carrega_a_voz_uma_vez_e_guarda_a_frase_repetida(monkeypatch):
    piper = PiperFalso()
    v, cargas = voz_falsa(monkeypatch, piper)
    await v.wav("Pronto.")
    await v.wav("Pronto.")
    await v.wav("Outra frase.")
    assert len(cargas) == 1
    assert piper.textos == ["Pronto.", "Outra frase."]


async def test_o_cache_tem_teto(monkeypatch):
    v, _ = voz_falsa(monkeypatch)
    for i in range(CACHE_MAX + 10):
        await v.wav(f"frase {i}")
    assert len(v._cache) == CACHE_MAX


async def test_texto_enorme_e_cortado_e_vazio_e_recusado(monkeypatch):
    piper = PiperFalso()
    v, _ = voz_falsa(monkeypatch, piper)
    await v.wav("a" * (TEXTO_MAX * 3))
    assert len(piper.textos[0]) == TEXTO_MAX
    with pytest.raises(ValueError):
        await v.wav("   ")


async def test_falha_ao_carregar_nao_e_tentada_de_novo_a_cada_frase(monkeypatch):
    v, cargas = voz_falsa(monkeypatch, erro=VozIndisponivel("sem rede"))
    for _ in range(3):
        with pytest.raises(VozIndisponivel, match="sem rede"):
            await v.wav("Oi.")
    assert len(cargas) == 1


def test_sem_o_pacote_instalado_a_voz_se_declara_indisponivel(monkeypatch):
    import builtins

    real = builtins.__import__

    def sem_piper(nome, *a, **k):
        if nome.split(".")[0] in ("piper", "piper_tts"):
            raise ImportError(nome)
        return real(nome, *a, **k)

    monkeypatch.setattr(builtins, "__import__", sem_piper)
    with pytest.raises(VozIndisponivel, match="piper-tts"):
        VozDoServidor("x", Path("/tmp"))._carregar()


# ---------- o endpoint ----------


@pytest.fixture
def cliente(monkeypatch):
    v, _ = voz_falsa(monkeypatch)
    monkeypatch.setattr(main, "voz", v)
    return TestClient(main.app)


TOKEN = {"X-Device-Token": main.config.device_token}


def test_tts_devolve_wav_para_quem_tem_o_token(cliente):
    r = cliente.post("/tts", json={"text": "Oi."}, headers=TOKEN)
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/wav"
    assert r.content[:4] == b"RIFF"


@pytest.mark.parametrize("cabecalho", [{}, {"X-Device-Token": "errado"}])
def test_tts_sem_token_ou_com_token_errado_e_401(cliente, cabecalho):
    assert cliente.post("/tts", json={"text": "Oi."}, headers=cabecalho).status_code == 401


def test_tts_o_token_nao_vale_na_url(cliente):
    # Token em URL acaba em log de proxy e em historico de navegador.
    r = cliente.post(f"/tts?token={main.config.device_token}", json={"text": "Oi."})
    assert r.status_code == 401


def test_tts_sem_voz_responde_503_que_a_pagina_le_como_use_o_navegador(monkeypatch):
    monkeypatch.setattr(main, "voz", None)
    assert TestClient(main.app).post("/tts", json={"text": "Oi."}, headers=TOKEN).status_code == 503

    v, _ = voz_falsa(monkeypatch, erro=VozIndisponivel("sem rede"))
    monkeypatch.setattr(main, "voz", v)
    assert TestClient(main.app).post("/tts", json={"text": "Oi."}, headers=TOKEN).status_code == 503


def test_tts_texto_vazio_e_400(cliente):
    assert cliente.post("/tts", json={"text": "  "}, headers=TOKEN).status_code == 400


def test_a_pagina_pede_a_voz_ao_gateway_com_o_token_no_cabecalho():
    pagina = (main.WEB / "index.html").read_text(encoding="utf-8")
    assert 'fetch("/tts"' in pagina and '"X-Device-Token": token' in pagina


def test_tts_a_caixinha_recebe_comprimido_e_o_estado_dela_vai_para_o_log(cliente, monkeypatch, caplog):
    monkeypatch.setattr(main, "comprimir", lambda wav: b"menor:" + wav[:4])
    with caplog.at_level("INFO"):
        r = cliente.post(
            "/tts",
            json={"text": "Oi.", "formato": "adpcm"},
            headers={**TOKEN, "X-Caixinha": "wifi=-71dBm falhas=2"},
        )
    assert r.content == b"menor:RIFF"
    assert "caixinha: wifi=-71dBm falhas=2" in caplog.text
