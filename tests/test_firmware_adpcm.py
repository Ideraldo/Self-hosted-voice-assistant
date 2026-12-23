"""O som comprimido da caixinha, conferido contra o FFmpeg (PyAV) dos dois lados.

A placa abre o que o gateway comprime e comprime o que o gateway abre. Um erro de
um passo aqui vira chiado, e na placa seria confundido com Wi-Fi ruim.
"""

from __future__ import annotations

import ctypes
import io
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

FONTE = Path(__file__).parent.parent / "firmware" / "main" / "adpcm.c"
CC = shutil.which("cc") or shutil.which("gcc")
pytestmark = pytest.mark.skipif(CC is None, reason="sem compilador C")


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    so = tmp_path_factory.mktemp("adpcm") / "adpcm.so"
    subprocess.run([CC, "-O2", "-shared", "-fPIC", "-Wall", "-Werror", "-o", so, FONTE], check=True)
    lib = ctypes.CDLL(str(so))
    lib.adpcm_tamanho.restype = lib.adpcm_wav.restype = ctypes.c_size_t
    lib.adpcm_tamanho.argtypes = [ctypes.c_size_t]
    lib.adpcm_wav.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int, ctypes.c_void_p]
    lib.adpcm_abrir.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p]
    return lib


def som(taxa: int, segundos: float = 1.3) -> np.ndarray:
    """Um tom que sobe com volume que ondula: mais dificil que fala, e repetivel."""
    t = np.arange(int(taxa * segundos)) / taxa
    x = np.sin(2 * np.pi * (150 * t + 400 * t * t)) * (0.55 + 0.45 * np.sin(2 * np.pi * 3 * t))
    return (x * 12000).astype(np.int16)


def ruido_db(original: np.ndarray, voltou: np.ndarray) -> float:
    n = len(original)
    assert len(voltou) >= n
    a = original.astype(float)
    return 10 * np.log10((a**2).mean() / ((a - voltou[:n]) ** 2).mean())


def abrir(lib, dados: bytes, bloco: int = 512) -> np.ndarray:
    partes = []
    for i in range(0, len(dados), bloco):
        pedaco = dados[i : i + bloco]
        pcm = np.zeros((bloco - 4) * 2 + 1, np.int16)
        partes.append(pcm[: lib.adpcm_abrir(pedaco, len(pedaco), pcm.ctypes.data)])
    return np.concatenate(partes)


def comprimir_na_placa(lib, pcm: np.ndarray, taxa: int) -> bytes:
    saida = ctypes.create_string_buffer(lib.adpcm_tamanho(len(pcm)))
    assert lib.adpcm_wav(pcm.ctypes.data, len(pcm), taxa, saida) == len(saida.raw)
    return saida.raw


def test_ida_e_volta(lib):
    pcm = som(16000)
    wav = comprimir_na_placa(lib, pcm, 16000)
    assert len(wav) < pcm.nbytes * 0.27
    assert ruido_db(pcm, abrir(lib, wav[48:])) > 28


@pytest.mark.parametrize("n", [1, 1016, 1017, 1018])
def test_tamanhos_nas_bordas_do_bloco(lib, n):
    pcm = som(16000)[:n]
    assert len(abrir(lib, comprimir_na_placa(lib, pcm, 16000)[48:])) >= n


def test_o_gateway_entende_a_fala_da_placa(lib):
    pytest.importorskip("av")
    from gateway.stt.ouvido import decodificar

    pcm = som(16000)
    voltou = decodificar(comprimir_na_placa(lib, pcm, 16000)) * 32768
    assert ruido_db(pcm, voltou) > 28


def test_a_placa_entende_a_voz_do_gateway(lib):
    pytest.importorskip("av")
    from gateway.tts.voz import comprimir

    pcm = som(22050)
    saida = io.BytesIO()
    with wave.open(saida, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(pcm.tobytes())
    pronto = comprimir(saida.getvalue())
    assert len(pronto) < pcm.nbytes * 0.27
    inicio = pronto.index(b"data") + 8
    assert ruido_db(pcm, abrir(lib, pronto[inicio:])) > 28


def test_bloco_curto_ou_estragado_nao_le_fora(lib):
    pcm = np.zeros(1017, np.int16)
    assert lib.adpcm_abrir(b"\x00\x00", 2, pcm.ctypes.data) == 0
    assert lib.adpcm_abrir(b"\xff\x7f\xff\x00" + b"\xff" * 10, 14, pcm.ctypes.data) == 21
