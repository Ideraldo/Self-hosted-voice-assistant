"""Os números do /painel: o arquivo de medidas virando o que a página desenha.

A conta é feita aqui, e não no navegador, para a página e o comando
`python -m gateway.metricas` nunca discordarem.
"""

from __future__ import annotations

import base64
import binascii
import hmac
import json
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from gateway.custos import CONFERIDA_EM, FONTE
from gateway.metricas import ETAPAS, ler, pedidos, percentil

SENHA_MINIMA = 16


def senha_certa(cabecalho: str, senha: str) -> bool:
    """O usuário é ignorado: só há um dono."""
    esquema, _, valor = cabecalho.partition(" ")
    if esquema.lower() != "basic":
        return False
    try:
        recebida = base64.b64decode(valor, validate=True).partition(b":")[2]
    except (binascii.Error, ValueError):
        return False
    return hmac.compare_digest(recebida, senha.encode())


def cabecalhos() -> dict[str, str]:
    return {
        "Cache-Control": "no-store",
        "X-Robots-Tag": "noindex",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        # Nada de fora: a página não carrega biblioteca nem manda número a ninguém.
        "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
        "script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
    }


def _usd(linhas: list[dict]) -> float:
    return sum(m.get("usd") or 0 for m in linhas)


def avaliacoes(arquivo: Path) -> list[dict]:
    """As últimas rodadas de `lab/avaliar.py`, a mais nova primeiro."""
    if not arquivo.exists():
        return []
    return [json.loads(linha) for linha in arquivo.read_text(encoding="utf-8").splitlines()[-10:]][::-1]


def montar(arquivo: Path, dias: int, fuso: str, limite: float) -> dict:
    agora = datetime.now(ZoneInfo(fuso))
    hoje = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    # O mês entra sempre inteiro: a previsão não depende do período escolhido.
    inicio = min(hoje - timedelta(days=dias - 1), hoje.replace(day=1))
    tudo = ler(arquivo, inicio) if arquivo.exists() else []

    def dia(m: dict) -> str:
        return datetime.fromisoformat(m["quando"]).astimezone(agora.tzinfo).date().isoformat()

    desde = (hoje - timedelta(days=dias - 1)).date().isoformat()
    linhas = [m for m in tudo if dia(m) >= desde]
    feitos, do_mes = pedidos(linhas), [m for m in pedidos(tudo) if dia(m) >= hoje.date().isoformat()[:8]]
    turnos = [m for m in linhas if "primeira_frase_ms" in m]

    por_dia: dict[str, float] = defaultdict(float)
    for m in feitos:
        por_dia[dia(m)] += m.get("usd") or 0

    # O que chegou em linha separada volta para o seu turno.
    extra: dict[str, dict] = defaultdict(dict)
    for m in linhas:
        codigo = m.get("turno")
        if not codigo or m.get("tipo") == "turno":
            continue
        if m["tipo"] == "llm":
            extra[codigo]["usd"] = extra[codigo].get("usd", 0) + (m.get("usd") or 0)
        elif m["tipo"] == "erro":
            extra[codigo]["erro"] = f"{m['onde']}: {m['erro']}"
        else:
            extra[codigo].update({k: v for k, v in m.items() if k.endswith("_ms")})
    campos = ("audio_s", "stt_ms", "primeira_frase_ms", "ferramentas", "entrada", "cache_lido",
              "saida", "carga", "certeza")
    ultimos = [
        {"quando": m["quando"], **{c: m.get(c) for c in campos}, **extra.get(m.get("turno"), {})}
        for m in turnos[-40:]
    ][::-1]

    versoes: dict[str, dict] = {}
    por_codigo = {m["turno"]: m for m in turnos if m.get("turno")}
    for m in feitos:
        if m.get("prompt") and m.get("motivo") == "conversa":
            v = versoes.setdefault(m["prompt"], {"desde": m["quando"], "turnos": set(), "usd": 0.0, "saida": []})
            v["turnos"].add(m.get("turno"))
            v["usd"] += m.get("usd") or 0
            v["saida"].append(m.get("saida") or 0)

    def da_versao(nome: str, v: dict) -> dict:
        esperas = [por_codigo[t]["primeira_frase_ms"] for t in v["turnos"] if t in por_codigo]
        return {
            "prompt": nome, "desde": v["desde"], "turnos": len(v["turnos"]),
            "usd_por_turno": v["usd"] / len(v["turnos"]), "saida": percentil(v["saida"], 0.5),
            "primeira_frase_ms": percentil(esperas, 0.5) if esperas else None,
        }

    caixinha = [m for m in tudo if m.get("tipo") == "caixinha"]
    estado = next((m for m in reversed(caixinha) if m.get("evento") == "estado"), {})
    ligacao = next((m for m in reversed(caixinha) if m.get("evento") != "estado"), {})
    sono = [m for m in linhas if "sono_min" in m]
    entrada, lido = sum(m.get("entrada") or 0 for m in feitos), sum(m.get("cache_lido") or 0 for m in feitos)
    gasto_mes = _usd(do_mes)
    return {
        "agora": agora.isoformat(timespec="seconds"),
        "dias": dias,
        "turnos": len(turnos),
        "custo": {
            "hoje": sum(m.get("usd") or 0 for m in do_mes if dia(m) == hoje.date().isoformat()),
            "limite": limite,
            "periodo": _usd(feitos),
            "aquecer": _usd([m for m in feitos if m.get("motivo") == "aquecer"]),
            "mes": gasto_mes,
            "sem_preco": sum(1 for m in feitos if m.get("usd") is None),
            "por_dia": [
                {"dia": d, "usd": por_dia.get(d, 0.0)}
                for d in ((hoje - timedelta(days=i)).date().isoformat() for i in range(dias - 1, -1, -1))
            ],
            "fonte": FONTE, "conferida_em": CONFERIDA_EM,
        },
        "tokens": {"entrada": entrada, "cache_lido": lido, "saida": sum(m.get("saida") or 0 for m in feitos)},
        "etapas": [
            {"campo": campo, "nome": nome, "n": len(v), "metade": percentil(v, 0.5), "nove": percentil(v, 0.9)}
            for campo, nome in ETAPAS
            if (v := [m[campo] for m in linhas if isinstance(m.get(campo), (int, float))])
        ],
        "erros": [
            {"onde": onde, "erro": erro, "n": n}
            for (onde, erro), n in Counter(
                (m["onde"], m["erro"]) for m in linhas if m.get("tipo") == "erro"
            ).most_common(20)
        ],
        "versoes": sorted((da_versao(n, v) for n, v in versoes.items()), key=lambda v: v["desde"], reverse=True),
        "caixinha": {
            "bateria": estado.get("bateria"), "wifi": estado.get("wifi"), "visto": estado.get("quando"),
            "evento": ligacao.get("evento"), "evento_em": ligacao.get("quando"),
            "sono_h": sum(m["sono_min"] for m in sono) / 60, "sono_pct": sum(m["sono_pct"] for m in sono),
        },
        "avaliacoes": avaliacoes(arquivo.with_name("avaliacoes.jsonl")),
        "ultimos": ultimos,
    }
