"""Per-stage timestamps, wired in from day one (plan section 11).

The latency budget is a product metric, not an optimisation to do later, so
every turn logs where its milliseconds went.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

log = logging.getLogger("ideraldinho.timing")


@dataclass
class Turn:
    """Marks named instants within one interaction and reports the gaps."""

    start: float = field(default_factory=time.perf_counter)
    marks: list[tuple[str, float]] = field(default_factory=list)
    #: O que o provedor contou, somado entre as rodadas do turno.
    uso: dict[str, int] = field(default_factory=dict)

    def mark(self, name: str) -> None:
        self.marks.append((name, time.perf_counter()))

    def somar(self, uso: dict[str, int]) -> None:
        for campo, valor in uso.items():
            self.uso[campo] = self.uso.get(campo, 0) + valor

    def resumo(self) -> dict[str, object]:
        """O turno em números, para `gateway/metricas.py`."""
        medidas: dict[str, object] = dict(self.uso)
        ferramentas: list[str] = []
        gasto = 0.0
        anterior = self.start
        for nome, em in self.marks:
            if nome == "primeira_frase":
                medidas["primeira_frase_ms"] = round((em - self.start) * 1000)
            elif nome.startswith("ferramenta:"):
                ferramentas.append(nome.removeprefix("ferramenta:"))
                gasto += em - anterior
            anterior = em
        if ferramentas:
            medidas["ferramentas"] = ferramentas
            medidas["ferramenta_ms"] = round(gasto * 1000)
        return medidas

    def report(self) -> str:
        previous = self.start
        parts = []
        for name, at in self.marks:
            parts.append(f"{name}={(at - previous) * 1000:.0f}ms")
            previous = at
        total = (previous - self.start) * 1000
        line = " ".join(parts) + f" total={total:.0f}ms"
        if self.uso:
            line += " " + " ".join(f"{k}={v}" for k, v in self.uso.items())
        log.info("turn %s", line)
        return line
