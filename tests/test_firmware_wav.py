"""O leitor de WAV da caixinha, compilado e rodado no PC.

O WAV chega aos pedacos: o leitor tem que dizer "ainda nao" sem ler alem do que
chegou, e acertar onde comeca o som quando o cabecalho se completa.
"""

from __future__ import annotations

import ctypes
import io
import shutil
import struct
import subprocess
import wave
from pathlib import Path

import pytest

FONTE = Path(__file__).parent.parent / "firmware" / "main" / "wav.c"
CC = shutil.which("cc") or shutil.which("gcc")

pytestmark = pytest.mark.skipif(CC is None, reason="sem compilador C")


class Wav(ctypes.Structure):
    _fields_ = [("taxa", ctypes.c_int), ("canais", ctypes.c_int), ("dados", ctypes.c_int), ("bloco", ctypes.c_int)]


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    so = tmp_path_factory.mktemp("wav") / "wav.so"
    subprocess.run([CC, "-shared", "-fPIC", "-Wall", "-Werror", "-o", so, FONTE], check=True)
    lib = ctypes.CDLL(str(so))
    lib.wav_ler.restype = ctypes.c_bool
    return lib


def ler(lib, dados: bytes):
    w = Wav()
    return (w.taxa, w.canais, w.dados) if lib.wav_ler(dados, len(dados), ctypes.byref(w)) else None


def do_gateway(taxa=22050, canais=1, largura=2) -> bytes:
    """O mesmo `wave` que gateway/tts/voz.py usa."""
    saida = io.BytesIO()
    with wave.open(saida, "wb") as w:
        w.setnchannels(canais)
        w.setsampwidth(largura)
        w.setframerate(taxa)
        w.writeframes(b"\x01\x02" * 100)
    return saida.getvalue()


def test_le_o_wav_do_gateway(lib):
    assert ler(lib, do_gateway()) == (22050, 1, 44)


def test_adpcm_diz_o_tamanho_do_bloco(lib):
    fmt = struct.pack("<HHIIHHHH", 0x11, 1, 22050, 11100, 512, 4, 2, 1017)
    wav = b"RIFF" + struct.pack("<I", 0) + b"WAVEfmt " + struct.pack("<I", 20) + fmt
    wav += b"data" + struct.pack("<I", 512) + bytes(512)
    w = Wav()
    assert lib.wav_ler(wav, len(wav), ctypes.byref(w))
    assert (w.taxa, w.canais, w.dados, w.bloco) == (22050, 1, 48, 512)


def test_cabecalho_pela_metade_espera_o_resto(lib):
    inteiro = do_gateway()
    assert all(ler(lib, inteiro[:n]) is None for n in range(44))
    assert ler(lib, inteiro[:44]) == (22050, 1, 44)


def test_pula_blocos_que_nao_conhece(lib):
    inteiro = do_gateway()
    extra = b"LIST" + struct.pack("<I", 5) + b"abcde\x00"  # impar: alinhado em par
    assert ler(lib, inteiro[:36] + extra + inteiro[36:]) == (22050, 1, 58)


@pytest.mark.parametrize("lixo", [b"<html>" * 20, do_gateway(largura=1), b"RIFF\xff\xff\xff\xffWAVEfmt \xff\xff\xff\xff" + b"x" * 60])
def test_recusa_o_que_nao_sabe_tocar(lib, lixo):
    assert ler(lib, lixo) is None
