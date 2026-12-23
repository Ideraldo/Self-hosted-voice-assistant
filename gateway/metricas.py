"""Quanto cada pedaço da espera custou, guardado para comparar um dia com outro.

O log do Docker some quando o contêiner é recriado, isto é, a cada atualização,
que é justo quando se quer saber se melhorou. Aqui vira uma linha de JSON por
medida em `gateway/data/metricas.jsonl`, que mora no volume. Só números e nomes
de ferramenta: **o que foi dito nunca entra no arquivo**.

    docker compose --env-file .env -f gateway/docker-compose.prod.yml \\
        exec gateway python -m gateway.metricas

A espera que importa (`espera_ms`) é medida pela caixinha: do fim da fala ao
primeiro som. As outras são os pedaços dela vistos do servidor.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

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

    def ligar(self, arquivo: Path = ARQUIVO) -> None:
        """Só o servidor liga: bancada e testes não sujam o arquivo."""
        self._arquivo = arquivo

    def gravar(self, **campos: object) -> None:
        if self._arquivo is None:
            return
        linha = {"quando": datetime.now().astimezone().isoformat(timespec="seconds"), **campos}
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
            self.gravar(voz_ms=round(ms))

    def caixinha(self, estado: str) -> None:
        achou = ESPERA.search(estado)
        if achou and 0 < int(achou[1]) <= ESPERA_MAXIMA_MS:
            self.gravar(espera_ms=int(achou[1]))
        if dormiu := SONO.search(estado):
            self.gravar(sono_min=int(dormiu[1]), sono_pct=int(dormiu[2]))


metricas = Metricas()


def percentil(valores: list[float], p: float) -> float:
    ordenados = sorted(valores)
    return ordenados[min(len(ordenados) - 1, int(p * len(ordenados)))]


def resumo(linhas: list[dict]) -> str:
    def valores(campo: str) -> list[float]:
        return [m[campo] for m in linhas if isinstance(m.get(campo), (int, float))]

    sono = ""
    if minutos := sum(valores("sono_min")):
        sono = f"dormiu {minutos / 60:.1f} h na bateria e gastou {sum(valores('sono_pct')):.0f}% dela"
    turnos = [m for m in linhas if "primeira_frase_ms" in m]
    if not turnos:
        nada = "Nenhum turno medido nesse período. Converse um pouco e rode de novo."
        return f"{nada}\n{sono}".strip()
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
