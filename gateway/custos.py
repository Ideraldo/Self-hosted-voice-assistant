"""Quanto cada pedido ao modelo custou, e quando parar de gastar.

A API não devolve preço, devolve **tokens** (pedaços de palavra), em quatro
contadores com quatro preços. A conta é feita aqui, na hora do pedido, e o valor
em dólar é gravado junto dos tokens: os tokens permitem recalcular se a tabela
abaixo estiver errada, e o dólar gravado não muda quando o preço mudar.

É estimativa. A fatura é a do Console da Anthropic.
"""

from __future__ import annotations

from dataclasses import dataclass

#: De onde saiu a tabela, e quando foi conferida.
FONTE = "https://platform.claude.com/docs/en/about-claude/pricing"
CONFERIDA_EM = "2026-12-24"


@dataclass(frozen=True)
class Preco:
    """Dólares por milhão de tokens."""

    entrada: float
    cache_escrito: float  # cache de uma hora, o que `llm/anthropic.py` pede
    cache_lido: float
    saida: float


#: O Haiku 5.5 cobra mais em pedido acima de 100 mil tokens; os daqui têm uns 6 mil.
PRECOS = {
    "claude-haiku-5-5": Preco(0.10, 0.20, 0.01, 0.50),
    "claude-haiku-4-5": Preco(1.00, 2.00, 0.10, 5.00),
    "claude-sonnet-5-6": Preco(2.00, 4.00, 0.10, 10.00),
    "claude-opus-5-6": Preco(4.00, 8.00, 0.20, 20.00),
}


def custo_usd(modelo: str, uso: dict) -> float | None:
    """O custo de um pedido; None se o modelo não está na tabela.

    `entrada` é o total: o que foi lido e escrito no cache é parte dela, e o resto
    paga o preço cheio. None, e não zero: custo desconhecido não é de graça.
    """
    preco = next((p for nome, p in PRECOS.items() if modelo.startswith(nome)), None)
    if preco is None:
        return None
    lido, escrito = uso.get("cache_lido", 0), uso.get("cache_escrito", 0)
    cheio = max(0, uso.get("entrada", 0) - lido - escrito)
    return (
        cheio * preco.entrada
        + escrito * preco.cache_escrito
        + lido * preco.cache_lido
        + uso.get("saida", 0) * preco.saida
    ) / 1_000_000


class LimiteDeGasto(Exception):
    """O gasto do dia chegou no teto: o pedido nem sai."""
