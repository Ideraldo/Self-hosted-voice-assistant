"""Falas para treinar o "Ideraldinho" da caixinha (ESP32-S3).

    python -m lab.wakeword.caixinha.gerar VOZ [VOZ ...]

Guarda a fala limpa, em 16 kHz, um .npz por voz. Ruido, eco, volume e o que vem
antes e depois do nome entram no treino, sorteados de novo a cada epoca.
"""

from __future__ import annotations

import random
import re
import sys
from pathlib import Path

import numpy as np

from lab.wakeword.gerar import ADVERSARIAS, PALAVRA, carregar_voz, sintetizar

SAIDA = Path("lab/wakeword/dados/caixinha")

COMANDOS = [
    "que horas são?", "toca uma música.", "pausa a música.", "vai chover amanhã?", "bom dia!",
    "aumenta o volume.", "qual é a capital da França?", "me conta uma piada.", "liga a luz do quarto.",
    "tudo bem com você?", "toca Pink Floyd.", "passa pra próxima.", "para de tocar.", "me acorda às sete.",
    "o que você acha disso?", "quanto é doze vezes oito?", "como está o tempo em São Paulo?", "boa noite.",
    "quem ganhou o jogo ontem?", "coloca um timer de dez minutos.",
]
#: Parecidas a mais do que as da lista original: as que dividem so um pedaco.
PARECIDAS = ADVERSARIAS + [
    "Idealzinho", "Ideraldinha", "Everaldo", "Geraldo", "Reginaldo", "Ivanildinho", "Heraldinho",
    "Eraldinho", "ideia do Dinho", "era o Dinho", "e era do Aldinho", "vi o Geraldinho", "um baldinho",
    "de ladinho", "caldinho", "saldinho", "federalzinho", "espera um pouquinho", "Alexa", "ei, Google",
    "Everaldinho, vem cá", "Ideraldo, vem cá", "Ideraldo, que horas são?",
]


def frases_do_diario() -> list[str]:
    """Portugues comum, e bastante: o texto do proprio projeto."""
    texto = "\n".join(p.read_text(encoding="utf-8") for p in sorted(Path("docs").glob("*.md")))
    texto = re.sub(r"```.*?```", " ", texto, flags=re.S)
    texto = re.sub(r"[`*_#>|\[\]()]", " ", texto)
    frases = [" ".join(f.split()) for f in re.split(r"(?<=[.!?:])\s", texto)]
    return sorted({f for f in frases
                   if 30 < len(f) < 160 and "deraldinho" not in f.lower() and "http" not in f and "\\" not in f})


def main(vozes: list[str]) -> None:
    SAIDA.mkdir(parents=True, exist_ok=True)
    frases = frases_do_diario()
    print(len(frases), "frases comuns")
    for nome in vozes:
        rng = random.Random(nome)
        voz = carregar_voz(nome)

        def dizer(texto: str) -> np.ndarray:
            a = sintetizar(voz, texto, rng.uniform(0.75, 1.35), rng.uniform(0.4, 1.0), rng.uniform(0.5, 1.1))
            forte = np.flatnonzero(np.abs(a) > 0.02 * np.abs(a).max())
            a = a[max(forte[0] - 320, 0):forte[-1] + 320]        # sem o silencio das pontas
            return (a / np.abs(a).max() * 0.9 * 32767).astype(np.int16)

        pontos = ["", ".", "!", "?", ",", "..."]
        grupos = {
            "nome": [dizer(PALAVRA + rng.choice(pontos)) for _ in range(260)],
            "chamada": [dizer(f"{PALAVRA}, {c}") for c in COMANDOS * 3],
            "parecida": [dizer(t) for t in PARECIDAS * 3],
            "comando": [dizer(c) for c in COMANDOS * 2],
            "frase": [dizer(f) for f in rng.sample(frases, 110)],
        }
        plano = {}
        for g, clipes in grupos.items():
            plano[g] = np.concatenate(clipes)
            plano[g + "_n"] = np.array([len(c) for c in clipes])
        np.savez(SAIDA / f"{nome}.npz", **plano)
        print(nome, {g: f"{plano[g + '_n'].sum() / 16000 / 60:.1f} min" for g in grupos}, flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
