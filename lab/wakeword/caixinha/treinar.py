"""Treina a rede que acorda a caixinha e escreve firmware/main/chamado_pesos.h.

    python -m lab.wakeword.caixinha.treinar [--ruidos pasta/com/wavs] [--reais pasta/com/wavs]

Precisa das falas de `gerar.py`. O som vira faixas pelo MESMO codigo C da placa
(firmware/main/chamado.c), para o treino nunca ver algo diferente do que ela ve.

`--ruidos`: o ESC-50 (github.com/karolpiczak/ESC-50, pasta audio/): 2000 sons
reais de casa, rua e bicho. `--reais`: gravacoes de gente dizendo outras coisas.
A voz faber, um quinto dos ruidos e as ultimas gravacoes ficam fora do treino.
"""

from __future__ import annotations

import argparse
import ctypes
import subprocess
import tempfile
import wave
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import torch
from scipy.signal import fftconvolve, resample_poly
from torch import nn
from torch.nn import functional as F

FALAS = Path("lab/wakeword/dados/caixinha")
PLACA = Path("firmware/main")
SR, PASSO, FAIXAS = 16000, 320, 40
QUADROS = 170                       # 3,4 s por exemplo
AMOSTRAS = QUADROS * PASSO
FORA = "faber"                      # a voz que so aparece na medicao
CANAIS, K0, K, SALTOS = 64, 5, 9, (1, 2, 3, 4)
AQUECE = 25

_dados: dict = {}


def compilar_faixas() -> str:
    pasta = Path(tempfile.gettempdir())
    laco = pasta / "faixas_laco.c"
    laco.write_text('#include "chamado.h"\nvoid tudo(const short *p, int n, float *o) { chamado_zerar();'
                    " for (int i = 0; i < n; i++) chamado_faixas(p + i * CHAMADO_PASSO, o + i * CHAMADO_FAIXAS); }\n")
    so = pasta / "faixas.so"
    subprocess.run(["gcc", "-O3", "-march=native", "-shared", "-fPIC", "-DCHAMADO_SEM_REDE", f"-I{PLACA}",
                    PLACA / "chamado.c", laco, "-o", so, "-lm"], check=True)
    return str(so)


def ler_wav(c: Path) -> np.ndarray:
    with wave.open(str(c), "rb") as w:
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, w.getnchannels())[:, 0]
        return a if w.getframerate() == SR else (
            np.clip(resample_poly(a.astype(np.float32), SR, w.getframerate()), -32767, 32767).astype(np.int16))


def carregar(ruidos: str, reais: str, medir: bool) -> dict:
    d: dict = {g: [] for g in ("nome", "chamada", "parecida", "comando", "frase", "real", "ruido")}
    for arq in sorted(FALAS.glob("*.npz")):
        if (FORA in arq.stem) != medir:
            continue
        z = np.load(arq)
        for g in ("nome", "chamada", "parecida", "comando", "frase"):
            d[g] += np.split(z[g], np.cumsum(z[g + "_n"])[:-1])
    r = sorted(Path(reais).glob("*.wav")) if reais else []
    d["real"] = [ler_wav(c) for c in (r[-20:] if medir else r[:-20])]
    s = sorted(Path(ruidos).glob("*.wav")) if ruidos else []
    d["ruido"] = [ler_wav(c) for c in s if c.name.startswith("5-") == medir]
    d["ruido"] = [x for x in d["ruido"] if np.abs(x).max() > 200]
    return d


def fala(rng, grupo) -> np.ndarray:
    a = _dados[grupo][rng.integers(len(_dados[grupo]))].astype(np.float32) / 32768
    v = rng.uniform(0.86, 1.17)     # mais grave e lento, ou mais agudo e rapido: outra pessoa
    n = int(len(a) / v)
    return np.interp(np.arange(n) * v, np.arange(len(a)), a).astype(np.float32) * rng.uniform(0.6, 1)


def por(tela, a, em) -> None:
    i, f = max(em, 0), min(em + len(a), len(tela))
    if f > i:
        tela[i:f] += a[i - em:f - em]


def qualquer(rng) -> np.ndarray:
    return fala(rng, rng.choice(["frase", "comando", "real"] if _dados["real"] else ["frase", "comando"], p=[0.5, 0.2, 0.3] if _dados["real"] else None))


def montar(rng, tipo: str):
    """Um exemplo de 3,4 s. Devolve (som, inicio, fim, folga) em quadros; inicio -1 = nao e o nome."""
    tela = np.zeros(AMOSTRAS, np.float32)
    ini = fim = -1
    folga = 0
    if tipo in ("nome", "chamada", "parecida"):
        a = fala(rng, tipo)
        em = int(rng.uniform(0.7, 2.1) * SR)
        por(tela, a, em)
        if rng.random() < 0.45:     # vinha falando, e chamou
            b = qualquer(rng)
            por(tela, b, em - len(b) - int(rng.uniform(0.02, 0.6) * SR))
        if tipo == "nome":
            if rng.random() < 0.5:
                por(tela, qualquer(rng), em + len(a) + int(rng.uniform(0.0, 0.4) * SR))
            ini, fim = em // PASSO, (em + len(a)) // PASSO
            folga = 14
        elif tipo == "chamada":     # a frase inteira de uma vez: o nome acaba em algum lugar daqui
            ini, fim, folga = em // PASSO, em // PASSO + 32, 45
    elif tipo == "fala":
        t = -int(rng.uniform(0, 1.5) * SR)
        while t < AMOSTRAS:
            b = qualquer(rng)
            por(tela, b, t)
            t += len(b) + int(rng.uniform(0.05, 0.7) * SR)

    if tipo != "ruido":
        if rng.random() < 0.65:     # o quarto: um eco que morre em 0,1 a 0,5 s
            n = int(rng.uniform(0.1, 0.5) * SR)
            eco = rng.standard_normal(n).astype(np.float32) * np.exp(-6.9 * np.arange(n) / n)
            eco[: int(0.002 * SR)] = 0
            eco *= rng.uniform(0.1, 0.9) / np.sqrt((eco**2).sum())
            eco[0] = 1
            tela = fftconvolve(tela, eco)[:AMOSTRAS].astype(np.float32)
        forte = np.sqrt((tela**2).mean() + 1e-9)
    else:
        forte = 0.05
    if _dados["ruido"] and (tipo == "ruido" or rng.random() < 0.85):
        r = _dados["ruido"][rng.integers(len(_dados["ruido"]))].astype(np.float32)
        r = np.roll(np.resize(r, max(AMOSTRAS, len(r))), rng.integers(len(r)))[:AMOSTRAS]
        tela = tela + r / np.sqrt((r**2).mean() + 1e-3) * forte * 10 ** (-rng.uniform(-2, 28) / 20)
    if tipo != "ruido" and rng.random() < 0.15:   # a televisao no fundo
        b = np.resize(qualquer(rng), AMOSTRAS)
        tela = tela + b * 10 ** (-rng.uniform(8, 22) / 20)

    # O microfone e a caixa colorem o som: uma curva suave sorteada.
    e = np.fft.rfft(tela)
    curva = np.interp(np.linspace(0, 1, len(e)), np.linspace(0, 1, 7) ** 2, rng.uniform(-9, 9, 7))
    tela = np.fft.irfft(e * 10 ** (curva / 20), AMOSTRAS)
    alvo = 10 ** (rng.uniform(-48, -12) / 20)
    tela = tela / np.sqrt((tela**2).mean() + 1e-9) * alvo
    tela = tela + rng.standard_normal(AMOSTRAS) * 10 ** (rng.uniform(-78, -58) / 20)
    return (np.clip(tela, -1, 1) * 32767).astype(np.int16), ini, fim, folga


def _comecar(so, ruidos, reais, medir):
    global _lib
    _lib = ctypes.CDLL(so)
    _lib.chamado_preparar()
    _dados.update(carregar(ruidos, reais, medir))


def _lote(args):
    semente, n = args
    rng = np.random.default_rng(semente)
    X = np.empty((n, QUADROS, FAIXAS), np.float16)
    Y = np.empty((n, 3), np.int16)
    saida = np.empty((QUADROS, FAIXAS), np.float32)
    for i in range(n):
        tipo = rng.choice(["nome", "chamada", "parecida", "fala", "ruido"], p=[0.27, 0.09, 0.24, 0.28, 0.12])
        som, *y = montar(rng, tipo)
        _lib.tudo(som.ctypes.data_as(ctypes.c_void_p), QUADROS, saida.ctypes.data_as(ctypes.c_void_p))
        X[i], Y[i] = saida, y
    return X, Y


def exemplos(n, semente, *comeco):
    with ProcessPoolExecutor(2, initializer=_comecar, initargs=comeco) as p:
        partes = list(p.map(_lote, [(semente * 100000 + i, 250) for i in range(n // 250)]))
    return torch.from_numpy(np.concatenate([a for a, _ in partes])), torch.from_numpy(np.concatenate([b for _, b in partes]))


class Rede(nn.Module):
    def __init__(self):
        super().__init__()
        self.c0 = nn.Conv1d(FAIXAS, CANAIS, K0, bias=False)
        self.n0 = nn.BatchNorm1d(CANAIS)
        self.cd = nn.ModuleList(nn.Conv1d(CANAIS, CANAIS, K, dilation=d, groups=CANAIS, bias=False) for d in SALTOS)
        self.nd = nn.ModuleList(nn.BatchNorm1d(CANAIS) for _ in SALTOS)
        self.cp = nn.ModuleList(nn.Conv1d(CANAIS, CANAIS, 1, bias=False) for _ in SALTOS)
        self.np = nn.ModuleList(nn.BatchNorm1d(CANAIS) for _ in SALTOS)
        self.f = nn.Conv1d(CANAIS, 1, 1)
        self.solta = nn.Dropout1d(0.1)

    def forward(self, x):                # (lote, faixas, tempo) -> (lote, tempo)
        x = F.relu(self.n0(self.c0(F.pad(x, (K0 - 1, 0)))))
        for d, cd, nd, cp, np_ in zip(SALTOS, self.cd, self.nd, self.cp, self.np):
            y = F.relu(nd(cd(F.pad(x, ((K - 1) * d, 0)))))
            x = x + F.relu(np_(cp(y)))
        return self.f(self.solta(x))[:, 0]


def perda(z, y):
    ini, fim, folga = y[:, 0:1].long(), y[:, 1:2].long(), y[:, 2:3].long()
    t = torch.arange(z.shape[1])[None]
    e_nome = ini >= 0
    # Acender so vale perto do fim do nome; no comeco dele, e bem depois, nao.
    acende = e_nome & (t >= fim - 4) & (t <= fim + folga)
    apaga = (t >= AQUECE) & (~e_nome | (t < ini + (fim - ini) * 0.55) | (t > fim + folga + 12))
    junto = F.avg_pool1d(F.pad(z, (4, 0), value=-6.0)[:, None], 5, 1)[:, 0]
    maior = junto.masked_fill(~acende, -30).max(1).values
    sim = F.softplus(-maior)[e_nome[:, 0]].mean()
    ruim = F.softplus(z).masked_fill(~apaga, 0)
    return sim + 2 * ruim.sum() / apaga.sum() + 1.0 * ruim.topk(8, 1).values.mean()


def pesos_em_c(rede: Rede) -> str:
    """Junta BatchNorm na convolucao e escreve os pesos, os grandes em 8 bits."""
    def fundir(c, n):
        g = (n.weight / torch.sqrt(n.running_var + n.eps)).detach()
        return (c.weight.detach() * g[:, None, None]).numpy(), (n.bias - n.running_mean * g).detach().numpy()

    def oito(w):
        e = np.abs(w).max(1, keepdims=True) / 127 + 1e-12
        return np.round(w / e).astype(int), e[:, 0]

    def lista(a):
        a = np.asarray(a)
        if a.ndim > 1:
            return "{" + ",\n".join(lista(x) for x in a) + "}"
        return "{" + ",".join(str(x) if a.dtype.kind == "i" else f"{x:.6g}f" for x in a).replace("e", "e") + "}"

    def f(x):
        return np.asarray(x, dtype=np.float64)

    w0, b0 = fundir(rede.c0, rede.n0)
    w0, e0 = oito(w0.transpose(0, 2, 1).reshape(CANAIS, -1))     # [canal][tempo][faixa]
    wd, bd, wp, ep, bp = [], [], [], [], []
    for cd, nd, cp, np_ in zip(rede.cd, rede.nd, rede.cp, rede.np):
        w, b = fundir(cd, nd)
        wd.append(w[:, 0].T); bd.append(b)
        w, b = fundir(cp, np_)
        w, e = oito(w[:, :, 0])
        wp.append(w); ep.append(e); bp.append(b)
    b, c, n = len(SALTOS), CANAIS, K0 * FAIXAS

    def num(x):
        t = f"{float(x):.6g}"
        return (t if "." in t or "e" in t else t + ".0") + "f"

    def flo(a):
        a = f(a)
        return "{" + (",\n".join(flo(x) for x in a) if a.ndim > 1 else ",".join(num(x) for x in a)) + "}"

    return "\n".join([
        "// Gerado por lab/wakeword/caixinha/treinar.py: a rede do \"Ideraldinho\". Nao edite.",
        "#pragma once", "#include <stdint.h>",
        f"#define CHAMADO_CANAIS {c}", f"#define CHAMADO_BLOCOS {b}", f"#define CHAMADO_K0 {K0}",
        f"#define CHAMADO_K {K}", f"#define CHAMADO_MAIOR_SALTO {max(SALTOS)}",
        f"static const int P_SALTO[{b}] = {lista(np.array(SALTOS))};",
        f"static const int8_t P_W0[{c}][{n}] = {lista(w0)};", f"static const float P_E0[{c}] = {flo(e0)};",
        f"static const float P_B0[{c}] = {flo(b0)};",
        f"static const float P_WD[{b}][{K}][{c}] = {flo(np.stack(wd))};", f"static const float P_BD[{b}][{c}] = {flo(np.stack(bd))};",
        f"static const int8_t P_WP[{b}][{c}][{c}] = {lista(np.stack(wp))};", f"static const float P_EP[{b}][{c}] = {flo(np.stack(ep))};",
        f"static const float P_BP[{b}][{c}] = {flo(np.stack(bp))};",
        f"static const float P_WF[{c}] = {flo(rede.f.weight.detach().numpy()[0, :, 0])};",
        f"static const float P_BF = {num(rede.f.bias.detach())};", ""])


def avaliar(rede, X, Y):
    rede.eval()
    with torch.no_grad():
        p = torch.cat([torch.sigmoid(rede(x.float().transpose(1, 2))) for x in X.split(256)])
    p = F.avg_pool1d(p[:, None], 5, 1)[:, 0]
    e = Y[:, 0] >= 0
    m = p[:, AQUECE:].max(1).values
    rede.train()
    return " ".join(f"{t:.2f}: {(m[e] > t).float().mean():.1%}/{(m[~e] > t).float().mean():.2%}" for t in (0.5, 0.7, 0.8, 0.9))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--ruidos", default="")
    p.add_argument("--reais", default="lab/finetune/dataset/wav")
    p.add_argument("--exemplos", type=int, default=30000)
    p.add_argument("--rodadas", type=int, default=3)
    p.add_argument("--epocas", type=int, default=6)
    a = p.parse_args()
    torch.manual_seed(1)
    so = compilar_faixas()
    Xm, Ym = exemplos(4000, 9999, so, a.ruidos, a.reais, True)
    rede = Rede()
    print(sum(x.numel() for x in rede.parameters()), "parametros", flush=True)
    opt = torch.optim.AdamW(rede.parameters(), lr=3e-3, weight_decay=1e-3)
    passos = a.rodadas * a.epocas * (a.exemplos // 128)
    ritmo = torch.optim.lr_scheduler.OneCycleLR(opt, 4e-3, total_steps=passos + 5, pct_start=0.15)
    for r in range(a.rodadas):
        X, Y = exemplos(a.exemplos, r + 1, so, a.ruidos, a.reais, False)
        for ep in range(a.epocas):
            soma = 0
            for i in torch.randperm(len(X)).split(128):
                if len(i) < 128:
                    continue
                x = X[i].float().transpose(1, 2)
                if ep % 2:                 # tapa um pedaco das faixas: nao depender de uma so
                    f0 = int(torch.randint(0, 34, ())); x[:, f0:f0 + int(torch.randint(1, 7, ()))] = 0
                opt.zero_grad()
                custo = perda(rede(x), Y[i])
                custo.backward()
                nn.utils.clip_grad_norm_(rede.parameters(), 2)
                opt.step(); ritmo.step()
                soma += custo.item() * 128
            print(f"rodada {r} epoca {ep}  custo {soma / len(X):.3f}  acorda/engana {avaliar(rede, Xm, Ym)}", flush=True)
        rede.eval()
        (PLACA / "chamado_pesos.h").write_text(pesos_em_c(rede), encoding="utf-8")
        torch.save(rede.state_dict(), FALAS / "rede.pt")
        rede.train()


if __name__ == "__main__":
    main()
