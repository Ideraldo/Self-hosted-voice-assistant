"""Mede a rede da caixinha como ela roda na placa: o mesmo C, em fluxo continuo.

    python -m lab.wakeword.caixinha.medir --ruidos pasta/com/wavs

Quantas chamadas acordam, e quantas vezes POR HORA ela acorda sem ninguem
chamar. So usa o que ficou fora do treino: a voz faber, um quinto dos ruidos e
as ultimas gravacoes reais.
"""

from __future__ import annotations

import argparse
import ctypes
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from lab.wakeword.caixinha import treinar as t

LIMIARES = (0.6, 0.7, 0.8, 0.9, 0.95)


def compilar(placa: Path = t.PLACA) -> ctypes.CDLL:
    pasta = Path(tempfile.mkdtemp())
    laco = pasta / "laco.c"
    laco.write_text('#include "chamado.h"\nvoid certezas(const short *p, int n, float *o) {'
                    " for (int i = 0; i < n; i++) o[i] = chamado_ouvir(p + i * CHAMADO_PASSO); }\n")
    subprocess.run(["gcc", "-O3", "-march=native", "-shared", "-fPIC", f"-I{placa}", placa / "chamado.c", laco,
                    "-o", pasta / "c.so", "-lm"], check=True)
    lib = ctypes.CDLL(str(pasta / "c.so"))
    lib.chamado_confirmar.argtypes = [ctypes.c_float, ctypes.c_float]
    lib.chamado_confirmar.restype = ctypes.c_bool
    lib.chamado_preparar()
    return lib


def certezas(lib, som: np.ndarray) -> np.ndarray:
    n = len(som) // t.PASSO
    o = np.empty(n, np.float32)
    lib.certezas(som.ctypes.data_as(ctypes.c_void_p), n, o.ctypes.data_as(ctypes.c_void_p))
    return o


def vezes(lib, c: np.ndarray, limiar: float) -> list[int]:
    lib.chamado_zerar()
    return [i for i, x in enumerate(c) if lib.chamado_confirmar(float(x), limiar)]


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--ruidos", default="")
    p.add_argument("--reais", default="lab/finetune/dataset/wav")
    p.add_argument("--chamadas", type=int, default=1500)
    p.add_argument("--horas", type=float, default=4)
    a = p.parse_args()
    lib = compilar()
    t._dados.update(t.carregar(a.ruidos, a.reais, True))
    rng = np.random.default_rng(5)

    print("de 100 chamadas, quantas acordam (limiar " + ", ".join(map(str, LIMIARES)) + ")")
    for tipo in ("nome", "chamada"):
        c = []
        for _ in range(a.chamadas // 2):
            som = t.montar(rng, tipo)[0]
            lib.chamado_zerar()
            c.append(certezas(lib, som))
        print(f"  {tipo:9}", *[f"{np.mean([bool(vezes(lib, x, l)) for x in c]):6.1%}" for l in LIMIARES])

    print("acordou sem ser chamada, por hora")
    for tipo in ("fala", "parecida", "ruido"):
        n = int(a.horas * 3600 / 3.4)
        lib.chamado_zerar()
        fita = np.concatenate([certezas(lib, t.montar(rng, tipo)[0]) for _ in range(n)])
        print(f"  {tipo:9}", *[f"{len(vezes(lib, fita, l)) / a.horas:6.1f}" for l in LIMIARES], flush=True)


if __name__ == "__main__":
    main()
