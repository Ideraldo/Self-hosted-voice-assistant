"""Quando a caixinha dorme de verdade (firmware/main/sono.c), rodado no PC.

O erro caro aqui e perder o alarme da manha: o relogio dela erra dormindo.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
from pathlib import Path

import pytest

FONTE = Path(__file__).parent.parent / "firmware" / "main" / "sono.c"
CC = shutil.which("cc") or shutil.which("gcc")
pytestmark = pytest.mark.skipif(CC is None or os.name == "nt", reason="sem compilador C")
AGORA = 1_800_000_000
i64 = ctypes.c_int64


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    so = tmp_path_factory.mktemp("sono") / "sono.so"
    subprocess.run([CC, "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror", "-o", so, FONTE], check=True)
    lib = ctypes.CDLL(str(so))
    for nome in ("noite", "hora", "cabe"):
        getattr(lib, f"sono_{nome}").restype = ctypes.c_bool
    lib.sono_cabe.argtypes = lib.sono_despertar.argtypes = lib.sono_cochilo.argtypes = [i64, i64]
    lib.sono_despertar.restype = lib.sono_cochilo.restype = i64
    return lib


def test_na_tomada_nunca_apaga(lib):
    assert not lib.sono_hora(True, True, False, 10**6)


@pytest.mark.parametrize("noite, quieto, minutos", [(True, False, 10), (False, False, 30), (True, True, 1)])
def test_na_bateria_apaga_depois_de_parado(lib, noite, quieto, minutos):
    assert not lib.sono_hora(False, noite, quieto, minutos * 60 - 1)
    assert lib.sono_hora(False, noite, quieto, minutos * 60)


def test_a_noite_vai_das_23_as_7(lib):
    assert [h for h in range(24) if lib.sono_noite(h)] == [0, 1, 2, 3, 4, 5, 6, 23]


@pytest.mark.parametrize("erro", [-0.05, 0.0, 0.05])
@pytest.mark.parametrize("horas", [0.5, 3, 8, 24])
def test_o_alarme_nunca_se_perde_com_o_relogio_errando(lib, horas, erro):
    """Dorme, religa, acerta o relogio, dorme de novo: sempre acordado antes."""
    alarme = AGORA + int(horas * 3600)
    real, sonos = AGORA, 0
    while lib.sono_cabe(real, alarme):
        dormir = lib.sono_despertar(real, alarme) - real
        real += int(dormir * (1 + erro)) + 90   # religar, acertar e parar de novo
        sonos += 1
        assert real < alarme
    assert sonos <= 6


def test_espia_o_cabo_a_cada_cinco_minutos_e_nao_passa_do_despertar(lib):
    assert lib.sono_cochilo(AGORA, 0) == 300
    assert lib.sono_cochilo(AGORA, AGORA + 40) == 40
    assert lib.sono_cochilo(AGORA, AGORA - 5) == 1
