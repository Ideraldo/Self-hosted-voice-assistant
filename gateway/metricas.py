"""Quanto cada pedaço da espera custou, guardado para comparar um dia com outro.

O log do Docker some quando o contêiner é recriado, isto é, a cada atualização,
que é justo quando se quer saber se melhorou. Aqui vira uma linha de JSON por
medida em `gateway/data/metricas.jsonl`, que mora no volume. Só números e nomes
de ferramenta: **o que foi dito nunca entra no arquivo**.

    docker compose --env-file .env -f gateway/docker-compose.prod.yml \\
        exec gateway python -m gateway.metricas

A espera que importa (`espera_ms`) é medida pela caixinha: do fim da fala ao
primeiro som. As outras são os pedaços dela vistos do servidor.

Cada linha tem um `tipo`: `turno` (uma conversa de ida e volta), `llm` (um pedido
ao modelo, com tokens e custo), `erro`, `caixinha`, `voz`, `espera`, `sono`. As que
são do mesmo turno levam o mesmo código em `turno`. A explicação inteira está em
docs/observabilidade.md.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
import uuid
from collections import Counter
from contextvars import ContextVar
from datetime import datetime, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

from gateway.custos import custo_usd

log = logging.getLogger("ideraldinho.metricas")

ARQUIVO = Path("gateway/data/metricas.jsonl")

#: Entre a transcrição pronta e a frase voltar pelo WebSocket. Depois disto, uma
#: frase igual é outra fala.
CASA_EM_S = 15.0
#: Acima disto não é espera: é um lembrete que tocou depois de um turno perdido.
ESPERA_MAXIMA_MS = 60_000

ESPERA = re.compile(r"\bespera=(\d{1,6})\b")
#: Minutos dormindo na bateria, e quantos por cento a noite gastou.
SONO = re.compile(r"\bsono=(\d{1,5}):(\d{1,3})\b")

BATERIA = re.compile(r"\bbat=(\d{1,3})\b")
WIFI = re.compile(r"\bwifi=(-\d{1,3})dBm")
FALHAS = re.compile(r"\bfalhas=(\d{1,6})\b")
#: De quanto em quanto tempo o estado da caixinha vira linha, se nada mudou.
CAIXINHA_A_CADA_S = 600.0

#: O turno em andamento nesta tarefa. É um `ContextVar` para o provedor de LLM saber
#: de quem é o pedido sem ninguém passar o código por todas as funções do caminho.
turno_atual: ContextVar[str | None] = ContextVar("turno_atual", default=None)

#: (campo, o que é), na ordem em que as coisas acontecem.
ETAPAS = [
    ("espera_ms", "ESPERA TOTAL, do fim da fala ao primeiro som"),
    ("stt_ms", "entender a fala (Whisper)"),
    ("rede_ms", "ida e volta do texto até a caixinha"),
    ("pensou_ms", "modelo pensando calado (só quando pensa)"),
    ("primeira_frase_ms", "do pedido à primeira frase pronta"),
    ("ferramenta_ms", "ferramentas (só quando usa)"),
    ("voz_ms", "gerar a voz da primeira frase"),
]


class Metricas:
    def __init__(self) -> None:
        self._arquivo: Path | None = None
        self._ouvido: tuple[str, float, dict] | None = None
        self._primeira = ""
        self._ultimo: str | None = None
        self._fuso: tzinfo | None = None
        self._limite = 0.0
        self._dia = ""
        self._gasto = 0.0
        self._avisou = False
        self._caixinha: tuple[int, float] | None = None
        #: O que este processo gastou, com o arquivo ligado ou não (a bancada usa).
        self.gasto_total = 0.0
        self.ultimo_prompt: str | None = None

    def ligar(self, arquivo: Path = ARQUIVO, fuso: str | None = None, limite: float = 0.0) -> None:
        """Só o servidor liga: bancada e testes não sujam o arquivo.

        O gasto de hoje é relido do arquivo: sem isso, reiniciar zeraria o limite.
        """
        self._arquivo = arquivo
        self._fuso = ZoneInfo(fuso) if fuso else None
        self._limite = limite
        self._virar_o_dia()
        if arquivo.exists():
            inicio = self._agora().replace(hour=0, minute=0, second=0, microsecond=0)
            self._gasto = sum(m.get("usd") or 0 for m in ler(arquivo, inicio) if m.get("tipo") == "llm")

    def _agora(self) -> datetime:
        return datetime.now(self._fuso) if self._fuso else datetime.now().astimezone()

    def _virar_o_dia(self) -> None:
        hoje = self._agora().date().isoformat()
        if hoje != self._dia:
            self._dia, self._gasto, self._avisou = hoje, 0.0, False

    # ---------- turno, modelo, erro ----------

    def comecar_turno(self) -> str:
        self._ultimo = uuid.uuid4().hex[:8]
        turno_atual.set(self._ultimo)
        return self._ultimo

    def llm(self, modelo: str, motivo: str, uso: dict, ms: float, turno: str | None, **mais) -> None:
        """Um pedido ao modelo. Todo pedido passa por aqui, inclusive o que ninguém ouve."""
        usd = custo_usd(modelo, uso)
        self._virar_o_dia()
        self._gasto += usd or 0
        self.gasto_total += usd or 0
        self.ultimo_prompt = mais.get("prompt") or self.ultimo_prompt
        if self._limite and not self._avisou and self._gasto >= 0.8 * self._limite:
            self._avisou = True
            log.warning("gasto de hoje: US$ %.4f, 80%% do limite de US$ %.2f", self._gasto, self._limite)
        self.gravar(
            tipo="llm", turno=turno, motivo=motivo, modelo=modelo, ms=round(ms), **uso, **mais,
            usd=None if usd is None else round(usd, 8),
        )

    def estourou(self) -> bool:
        self._virar_o_dia()
        return self._limite > 0 and self._gasto >= self._limite

    def erro(self, onde: str, exc: BaseException | str) -> None:
        """Só a classe e o status: a mensagem de um erro pode trazer o que foi dito."""
        nome = exc if isinstance(exc, str) else type(exc).__name__
        status = getattr(exc, "status", None)
        self.gravar(
            tipo="erro", turno=turno_atual.get(), onde=onde,
            erro=f"{nome} {status}" if isinstance(status, int) else nome,
        )

    def gravar(self, **campos: object) -> None:
        if self._arquivo is None:
            return
        linha = {"quando": self._agora().isoformat(timespec="seconds"), **campos}
        try:
            with self._arquivo.open("a", encoding="utf-8") as f:
                f.write(json.dumps(linha, ensure_ascii=False) + "\n")
        except OSError as exc:  # medir nunca derruba um turno
            log.warning("metricas desligadas: %s", exc)
            self._arquivo = None

    # O turno chega em três pedidos separados (/stt, WebSocket, /tts). O texto é
    # o que os liga, e fica só na memória.

    def ouviu(self, texto: str, **campos: object) -> None:
        self._ouvido = (texto.strip(), time.monotonic(), campos)

    def do_ouvido(self, texto: str) -> dict:
        """As medidas da transcrição que virou esta frase, ou nada."""
        guardado, self._ouvido = self._ouvido, None
        if guardado is None:
            return {}
        dito, quando, campos = guardado
        passou = time.monotonic() - quando
        if dito != texto.strip() or passou > CASA_EM_S:
            return {}
        return {**campos, "rede_ms": round(passou * 1000)}

    def primeira_frase(self, texto: str) -> None:
        self._primeira = " ".join(texto.split())

    def sintetizou(self, texto: str, ms: float) -> None:
        """Só a primeira frase conta: as outras são geradas enquanto ela toca."""
        if self._primeira and " ".join(texto.split()) == self._primeira:
            self._primeira = ""
            self.gravar(tipo="voz", turno=self._ultimo, voz_ms=round(ms))

    def caixinha(self, estado: str) -> None:
        achou = ESPERA.search(estado)
        if achou and 0 < int(achou[1]) <= ESPERA_MAXIMA_MS:
            self.gravar(tipo="espera", turno=self._ultimo, espera_ms=int(achou[1]))
        if dormiu := SONO.search(estado):
            self.gravar(tipo="sono", sono_min=int(dormiu[1]), sono_pct=int(dormiu[2]))
        if bateria := BATERIA.search(estado):
            pct, agora = int(bateria[1]), time.monotonic()
            # Vem em todo pedido; vira linha quando muda, para o arquivo não inchar.
            if self._caixinha is None or self._caixinha[0] != pct or agora - self._caixinha[1] > CAIXINHA_A_CADA_S:
                self._caixinha = (pct, agora)
                wifi, falhas = WIFI.search(estado), FALHAS.search(estado)
                self.gravar(
                    tipo="caixinha", evento="estado", bateria=pct,
                    wifi=int(wifi[1]) if wifi else None, falhas=int(falhas[1]) if falhas else None,
                )


metricas = Metricas()


def carga() -> float | None:
    """Quantos processos disputam o processador, na média do último minuto."""
    try:
        return round(os.getloadavg()[0], 2)
    except (AttributeError, OSError):  # Windows
        return None


def percentil(valores: list[float], p: float) -> float:
    ordenados = sorted(valores)
    return ordenados[min(len(ordenados) - 1, int(p * len(ordenados)))]


def pedidos(linhas: list[dict]) -> list[dict]:
    """Os pedidos ao modelo. Turno de antes do registro por pedido entra como um."""
    antigos = [
        {**m, "tipo": "llm", "motivo": "conversa", "usd": custo_usd("claude-haiku-5-5", m)}
        for m in linhas
        if m.get("entrada") and "tipo" not in m
    ]
    return antigos + [m for m in linhas if m.get("tipo") == "llm"]


def linhas_de_custo(linhas: list[dict]) -> list[str]:
    feitos = pedidos(linhas)
    if not feitos:
        return []
    total = sum(m.get("usd") or 0 for m in feitos)
    aquecer = sum(m.get("usd") or 0 for m in feitos if m.get("motivo") == "aquecer")
    turnos = sum(1 for m in linhas if "primeira_frase_ms" in m) or 1
    saida = [
        f"custo: US$ {total:.4f} em {len(feitos)} pedidos ao modelo "
        f"(US$ {total / turnos:.5f} por turno; US$ {aquecer:.4f} foi aquecimento)"
    ]
    if sem_preco := sum(1 for m in feitos if m.get("usd") is None):
        saida.append(f"{sem_preco} pedidos sem preço na tabela: o custo acima está incompleto")
    return saida


def linhas_de_erro(linhas: list[dict]) -> list[str]:
    erros = Counter((m["onde"], m["erro"]) for m in linhas if m.get("tipo") == "erro")
    return [f"erro em {onde}: {erro} ({n}x)" for (onde, erro), n in erros.most_common(8)]


def resumo(linhas: list[dict]) -> str:
    def valores(campo: str) -> list[float]:
        return [m[campo] for m in linhas if isinstance(m.get(campo), (int, float))]

    sono = ""
    if minutos := sum(valores("sono_min")):
        sono = f"dormiu {minutos / 60:.1f} h na bateria e gastou {sum(valores('sono_pct')):.0f}% dela"
    turnos = [m for m in linhas if "primeira_frase_ms" in m]
    if not turnos:
        nada = "Nenhum turno medido nesse período. Converse um pouco e rode de novo."
        return "\n".join([nada, *linhas_de_custo(linhas), *linhas_de_erro(linhas), sono]).strip()
    saida = [f"{len(turnos)} turnos", "", f"{'metade até':>10} {'9 em 10 até':>12} {'medidas':>8}"]
    for campo, nome in ETAPAS:
        v = valores(campo)
        if v:
            saida.append(
                f"{percentil(v, 0.5) / 1000:>9.2f}s {percentil(v, 0.9) / 1000:>11.2f}s {len(v):>8}  {nome}"
            )
    saida.append("")
    do_modelo = [m for m in turnos if m.get("entrada")]
    if do_modelo:
        pensou = sum(1 for m in do_modelo if m.get("pensou_ms"))
        cache = sum(1 for m in do_modelo if m.get("cache_lido"))
        saida.append(f"pensou antes de responder em {pensou} de {len(do_modelo)} turnos")
        saida.append(f"aproveitou o cache do prompt em {cache} de {len(do_modelo)} turnos")
    saida.append(f"perguntou de volta em {sum(bool(m.get('perguntou')) for m in turnos)} de {len(turnos)} turnos")
    if certezas := valores("certeza"):
        # -1 é onde o próprio Whisper considera que não entendeu.
        ruins = sum(1 for c in certezas if c < -1)
        saida.append(f"ouviu mal em {ruins} de {len(certezas)} falas")
    saida += linhas_de_custo(linhas) + linhas_de_erro(linhas)
    if sono:
        saida.append(sono)
    return "\n".join(saida)


def ler(arquivo: Path, desde: datetime) -> list[dict]:
    linhas = []
    for bruta in arquivo.read_text(encoding="utf-8").splitlines():
        try:
            medida = json.loads(bruta)
            if datetime.fromisoformat(medida["quando"]) >= desde:
                linhas.append(medida)
        except (ValueError, KeyError, TypeError):
            continue  # linha cortada por uma queda no meio da escrita
    return linhas


def main() -> int:
    p = argparse.ArgumentParser(description="Onde o tempo da resposta foi parar.")
    p.add_argument("--horas", type=float, default=24 * 7, help="olhar só as últimas N horas (padrão: 7 dias)")
    p.add_argument("--arquivo", type=Path, default=ARQUIVO)
    a = p.parse_args()
    if not a.arquivo.exists():
        print("Ainda não há medidas. Converse um pouco com ele e rode de novo.")
        return 0
    print(resumo(ler(a.arquivo, datetime.now().astimezone() - timedelta(hours=a.horas))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
