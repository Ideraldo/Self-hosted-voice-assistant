"""O ouvido da caixinha ("Ideraldinho"), compilado e rodado no PC.

Nao mede acerto, que precisa das vozes e fica em lab/wakeword/caixinha/medir.py.
Aqui: silencio, ruido e um apito nao acordam, e quem confirma nao repete.
"""

from __future__ import annotations

import ctypes
import random
import shutil
import subprocess
from pathlib import Path

import pytest

PLACA = Path(__file__).parent.parent / "firmware" / "main"
CC = shutil.which("cc") or shutil.which("gcc")
PASSO = 320

pytestmark = pytest.mark.skipif(CC is None, reason="sem compilador C")


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    so = tmp_path_factory.mktemp("chamado") / "chamado.so"
    subprocess.run([CC, "-O2", "-shared", "-fPIC", "-Wall", "-Werror", PLACA / "chamado.c", "-o", so, "-lm"], check=True)
    lib = ctypes.CDLL(str(so))
    lib.chamado_ouvir.restype = ctypes.c_float
    lib.chamado_confirmar.argtypes = [ctypes.c_float, ctypes.c_float]
    lib.chamado_confirmar.restype = ctypes.c_bool
    lib.chamado_preparar.restype = ctypes.c_bool
    assert lib.chamado_preparar()
    return lib


def acordou(lib, amostra, segundos=20):
    lib.chamado_zerar()
    for q in range(segundos * 50):
        bloco = (ctypes.c_int16 * PASSO)(*(int(amostra(q * PASSO + i)) for i in range(PASSO)))
        c = lib.chamado_ouvir(bloco)
        assert 0 <= c <= 1
        if lib.chamado_confirmar(c, 0.8):
            return True
    return False


@pytest.mark.parametrize("som", ["silencio", "desvio", "chiado", "apito", "estouro"])
def test_o_que_nao_e_fala_nao_acorda(lib, som):
    r = random.Random(3)
    sons = {
        "silencio": lambda i: 0,
        "desvio": lambda i: 900,
        "chiado": lambda i: r.gauss(0, 800),
        "apito": lambda i: 6000 if i // 8 % 2 else -6000,
        "estouro": lambda i: r.choice((-32768, 32767)),
    }
    assert not acordou(lib, sons[som])


def test_confirma_uma_vez_e_descansa(lib):
    lib.chamado_zerar()
    vezes = [i for i in range(200) if lib.chamado_confirmar(0.99, 0.8)]
    assert len(vezes) == 3            # o aquecimento, e depois uma a cada 1,5 s
    assert vezes[1] - vezes[0] == 76
    lib.chamado_zerar()
    assert not any(lib.chamado_confirmar(1.0 if i % 25 == 0 else 0.0, 0.8) for i in range(200))
