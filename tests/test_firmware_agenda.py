"""A agenda da caixinha (firmware/main/agenda.c), compilada e rodada no PC.

Um alarme errado se descobre dormindo. Aqui ficam as viradas de dia, de semana e
de mes, o que repete, e o "qual eu cancelo?".
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

import pytest

FONTE = Path(__file__).parent.parent / "firmware" / "main" / "agenda.c"
CC = shutil.which("cc") or shutil.which("gcc")
pytestmark = pytest.mark.skipif(CC is None or os.name == "nt", reason="sem compilador C")

TIMER, ALARME, LEMBRETE = 1, 2, 3
SEM_DIA, HOJE, AMANHA = -1, 100, 101
DOMINGO, SEGUNDA, TERCA = 0, 1, 2
UMA_VEZ, TODO_DIA, UTEIS = 0, 1, 2


class Item(ctypes.Structure):
    _fields_ = [
        ("quando", ctypes.c_int64), ("duracao", ctypes.c_int32), ("tipo", ctypes.c_uint8),
        ("repetir", ctypes.c_uint8), ("hora", ctypes.c_uint8), ("minuto", ctypes.c_uint8),
        ("texto", ctypes.c_char * 96),
    ]


class Agenda(ctypes.Structure):
    _fields_ = [("versao", ctypes.c_int32), ("n", ctypes.c_int32), ("itens", Item * 16)]


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    so = tmp_path_factory.mktemp("agenda") / "agenda.so"
    subprocess.run(
        [CC, "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror", "-fsanitize=undefined",
         "-fno-sanitize-recover", "-o", so, FONTE],
        check=True,
    )
    lib = ctypes.CDLL(str(so))
    for nome in ("timer", "marcar", "lembrar_em", "cancelar", "vencido", "valida"):
        getattr(lib, f"agenda_{nome}").restype = ctypes.c_bool
    return lib


@pytest.fixture(autouse=True)
def fuso(monkeypatch):
    monkeypatch.setenv("TZ", "<-03>3")  # o mesmo da placa
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def t(texto: str) -> int:
    return int(datetime.fromisoformat(texto).timestamp())


AGORA = "2026-12-22 21:30:00"  # terca


class Caixinha:
    def __init__(self, lib, agora=AGORA) -> None:
        self.lib, self.a, self.agora = lib, Agenda(), t(agora)
        self.buf = ctypes.create_string_buffer(700)

    def _falou(self, r):
        self.certo = r
        return self.buf.value.decode()

    def _t(self):
        return ctypes.c_int64(self.agora)

    def timer(self, s):
        return self._falou(self.lib.agenda_timer(ctypes.byref(self.a), self._t(), s, self.buf, 700))

    def marcar(self, h, m=0, dia=SEM_DIA, repetir=UMA_VEZ, tipo=ALARME, texto=None):
        return self._falou(self.lib.agenda_marcar(
            ctypes.byref(self.a), self._t(), tipo, h, m, dia, repetir,
            texto.encode() if texto else None, self.buf, ctypes.c_size_t(700)))

    def lembrar_em(self, s, texto):
        return self._falou(self.lib.agenda_lembrar_em(
            ctypes.byref(self.a), self._t(), s, texto.encode(), self.buf, 700))

    def listar(self):
        self.lib.agenda_listar(ctypes.byref(self.a), self._t(), self.buf, 700)
        return self.buf.value.decode()

    def cancelar(self, tipo=0, hora=-1, minuto=0, texto=None, todos=False):
        return self._falou(self.lib.agenda_cancelar(
            ctypes.byref(self.a), self._t(), tipo, hora, minuto,
            texto.encode() if texto else None, todos, self.buf, ctypes.c_size_t(700)))

    def vencido(self, quando: str):
        i = Item()
        ok = self.lib.agenda_vencido(ctypes.byref(self.a), ctypes.c_int64(t(quando)), ctypes.byref(i))
        return i if ok else None

    def horario(self, i=0):
        return datetime.fromtimestamp(self.a.itens[i].quando).strftime("%Y-%m-%d %H:%M")


@pytest.fixture
def c(lib):
    return Caixinha(lib)


class TestMarcar:
    @pytest.mark.parametrize(
        ("args", "quando", "fala"),
        [
            (dict(h=7, m=30), "2026-12-23 07:30", "Alarme marcado pra amanhã às 7 e meia."),
            (dict(h=22), "2026-12-22 22:00", "Alarme marcado pra hoje às vinte e duas horas."),
            (dict(h=1, dia=AMANHA), "2026-12-23 01:00", "Alarme marcado pra amanhã à uma hora."),
            (dict(h=0), "2026-12-23 00:00", "Alarme marcado pra amanhã à meia-noite."),
            (dict(h=6, m=5, dia=SEGUNDA), "2026-12-28 06:05", "Alarme marcado pra segunda às 6 e 5."),
            (dict(h=8, dia=TERCA), "2026-12-29 08:00", "Alarme marcado pra terça às 8 horas."),
            (dict(h=7, repetir=UTEIS), "2026-12-23 07:00", "Alarme marcado, de segunda a sexta, às 7 horas."),
            (dict(h=7, repetir=TODO_DIA), "2026-12-23 07:00", "Alarme marcado pra todo dia às 7 horas."),
        ],
    )
    def test_horarios(self, c, args, quando, fala):
        assert c.marcar(**args) == fala
        assert c.certo and c.horario() == quando

    def test_amanha_dito_de_madrugada_e_amanha_mesmo(self, lib):
        c = Caixinha(lib, "2026-12-22 05:00:00")
        c.marcar(6, dia=AMANHA)
        assert c.horario() == "2026-12-23 06:00"

    def test_hoje_que_ja_passou_nao_vira_amanha_calado(self, c):
        assert c.marcar(20, dia=HOJE) == "Esse horário já passou hoje."
        assert not c.certo and c.a.n == 0

    def test_virada_de_ano(self, lib):
        c = Caixinha(lib, "2026-12-31 23:00:00")
        c.marcar(9)
        assert c.horario() == "2027-01-01 09:00"

    def test_lembrete(self, c):
        assert c.marcar(8, tipo=LEMBRETE, texto="tomar o remédio") == (
            "Beleza, te lembro de tomar o remédio amanhã às 8 horas."
        )
        assert c.lembrar_em(1200, "tirar o bolo") == "Beleza, daqui a 20 minutos te lembro de tirar o bolo."

    @pytest.mark.parametrize(
        ("s", "fala"),
        [(600, "10 minutos"), (60, "1 minuto"), (5400, "uma hora e 30 minutos"), (90, "1 minuto e 30 segundos")],
    )
    def test_timer(self, c, s, fala):
        assert c.timer(s) == f"Timer de {fala}."

    @pytest.mark.parametrize("args", [dict(h=24), dict(h=-1), dict(h=7, m=60)])
    def test_horario_impossivel(self, c, args):
        assert c.marcar(**args) == "Não entendi o horário." and c.a.n == 0

    def test_cheia(self, c):
        for _ in range(16):
            c.timer(60)
        assert "demais" in c.timer(60) and c.a.n == 16

    def test_texto_enorme_nao_parte_acento(self, c):
        c.lembrar_em(60, "é" * 200)
        assert c.a.itens[0].texto.decode() == "é" * 47


class TestListarECancelar:
    def test_em_ordem_de_vencimento(self, c):
        assert c.listar() == "Não tem nada marcado."
        c.marcar(7, repetir=TODO_DIA)
        c.timer(600)
        c.agora += 330
        assert c.listar() == "Tem timer de 10 minutos, faltam 5 minutos; alarme todo dia às 7 horas."

    def test_um_so_cancela_direto(self, c):
        c.marcar(7)
        assert c.cancelar() == "Cancelei: alarme amanhã às 7 horas." and c.a.n == 0

    def test_mais_de_um_pergunta_e_nao_apaga(self, c):
        c.marcar(7)
        c.marcar(9)
        assert c.cancelar(ALARME).endswith("Qual eu cancelo?") and c.certo and c.a.n == 2
        c.cancelar(hora=9)
        assert not c.certo and c.a.n == 1 and c.a.itens[0].hora == 7

    def test_as_sete_acha_o_das_dezenove(self, c):
        c.marcar(19)
        c.marcar(9)
        c.cancelar(hora=7)
        assert [c.a.itens[i].hora for i in range(c.a.n)] == [9]

    def test_pelo_assunto_sem_acento(self, c):
        c.lembrar_em(600, "tomar o Remédio")
        c.lembrar_em(700, "ligar pra mãe")
        c.cancelar(texto="remedio")
        assert c.a.n == 1 and c.a.itens[0].texto.decode() == "ligar pra mãe"

    def test_todos_de_um_tipo(self, c):
        for h in (6, 7, 8):
            c.marcar(h)
        c.timer(60)
        assert c.cancelar(ALARME, todos=True) == "Cancelei os 3."
        assert c.a.n == 1 and c.a.itens[0].tipo == TIMER


class TestVencer:
    def test_so_na_hora_e_uma_vez(self, c):
        c.marcar(7)
        assert c.vencido("2026-12-23 06:59:59") is None
        assert c.vencido("2026-12-23 07:00:00").tipo == ALARME
        assert c.vencido("2026-12-23 07:00:01") is None and c.a.n == 0

    def test_dias_uteis_pula_o_fim_de_semana(self, lib):
        c = Caixinha(lib, "2026-12-25 06:00:00")  # sexta
        c.marcar(7, repetir=UTEIS)
        assert c.vencido("2026-12-25 07:00:00")
        assert c.horario() == "2026-12-28 07:00"

    def test_desligado_na_hora_nao_toca_de_tarde_mas_lembra(self, c):
        c.marcar(7)
        c.marcar(7, repetir=TODO_DIA)
        c.marcar(8, tipo=LEMBRETE, texto="x")
        assert c.vencido("2026-12-23 15:00:00").tipo == LEMBRETE
        assert c.vencido("2026-12-23 15:00:00") is None
        assert c.a.n == 1 and c.horario() == "2026-12-24 07:00"

    def test_atraso_pequeno_ainda_toca(self, c):
        c.timer(60)
        assert c.vencido("2026-12-22 21:35:00").tipo == TIMER


def test_memoria_estragada_e_recusada(lib):
    c = Caixinha(lib)
    c.timer(5)
    assert lib.agenda_valida(ctypes.byref(c.a))
    c.a.itens[0].tipo = 9
    assert not lib.agenda_valida(ctypes.byref(c.a))
    c.a.n = 99
    assert not lib.agenda_valida(ctypes.byref(c.a))


def test_a_placa_conhece_todas_as_ferramentas_que_o_gateway_oferece():
    from gateway.tools import CAIXINHA_TOOLS

    tarefas = (FONTE.parent / "tarefas.c").read_text(encoding="utf-8")
    for ferramenta in CAIXINHA_TOOLS:
        assert f'"{ferramenta.name}"' in tarefas
        for nome, regra in ferramenta.parameters["properties"].items():
            assert f'"{nome}"' in tarefas
            assert all(f'"{v}"' in tarefas for v in regra.get("enum", []))
