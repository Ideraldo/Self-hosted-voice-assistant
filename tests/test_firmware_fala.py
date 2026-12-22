"""O detector de fim de fala da caixinha, compilado e rodado no PC.

E a unica parte do firmware que da para testar sem a placa, e a que mais
precisa: um detector que nunca acha o fim parece um aparelho que nao responde.
"""

from __future__ import annotations

import ctypes
import random
import shutil
import subprocess
from pathlib import Path

import pytest

FONTE = Path(__file__).parent.parent / "firmware" / "main" / "fala.c"
CC = shutil.which("cc") or shutil.which("gcc")
SEGUE, TERMINOU, NINGUEM = 0, 1, 2

pytestmark = pytest.mark.skipif(CC is None, reason="sem compilador C")


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    so = tmp_path_factory.mktemp("fala") / "fala.so"
    subprocess.run([CC, "-shared", "-fPIC", "-Wall", "-Werror", "-o", so, FONTE], check=True)
    lib = ctypes.CDLL(str(so))
    lib.fala_bloco.argtypes = [ctypes.c_void_p, ctypes.c_float]
    return lib


def rodar(lib, niveis):
    """Devolve (veredito, ms em que saiu)."""
    estado = ctypes.create_string_buffer(4096)
    lib.fala_iniciar(estado)
    for i, nivel in enumerate(niveis):
        v = lib.fala_bloco(estado, nivel)
        if v != SEGUE:
            return v, (i + 1) * 20
    return SEGUE, len(niveis) * 20


def ruido(nivel, ms, sorte):
    return [nivel * sorte.uniform(0.75, 1.25) for _ in range(ms // 20)]


def fala(nivel, fundo, ms, sorte):
    """Silabas de 160 ms com uma queda de 60 ms entre elas."""
    saida = []
    for i in range(ms // 20):
        alto = i % 11 < 8
        saida.append(fundo * sorte.uniform(0.75, 1.25) + (nivel * sorte.uniform(0.6, 1.2) if alto else 0))
    return saida


@pytest.mark.parametrize("fundo,voz", [(20, 400), (100, 1500), (400, 3000), (900, 6000)])
def test_para_logo_depois_da_fala_em_qualquer_ambiente(lib, fundo, voz):
    s = random.Random(1)
    v, ms = rodar(lib, ruido(fundo, 600, s) + fala(voz, fundo, 2500, s) + ruido(fundo, 6000, s))
    assert v == TERMINOU
    assert 3100 + 1300 < ms < 3100 + 2300


@pytest.mark.parametrize("fundo", [20, 700, 3000])
def test_so_barulho_nao_e_fala(lib, fundo):
    s = random.Random(2)
    assert rodar(lib, ruido(fundo, 9000, s)) == (NINGUEM, 7000)


def test_fala_longa_nao_e_cortada(lib):
    s = random.Random(3)
    v, _ = rodar(lib, ruido(100, 400, s) + fala(1500, 100, 12000, s))
    assert v == SEGUE


def test_pausa_de_um_segundo_no_meio_nao_corta(lib):
    s = random.Random(4)
    audio = ruido(100, 400, s) + fala(1500, 100, 1500, s) + ruido(100, 1000, s) + fala(1500, 100, 1500, s)
    assert rodar(lib, audio)[0] == SEGUE


def test_um_clique_nao_vale_como_fala(lib):
    s = random.Random(5)
    v, _ = rodar(lib, ruido(20, 1000, s) + [300] + ruido(20, 7000, s))
    assert v == NINGUEM
