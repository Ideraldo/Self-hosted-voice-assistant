"""Compara modelos de LLM nas ferramentas reais do Ideraldinho.

    # as chaves vêm do ambiente (ou do .env), uma por provedor
    python -m lab.run_llm --modelo anthropic:claude-haiku-5-5 --modelo openai:ID_DO_MODELO

    # mais repetições, e a tabela salva em lab/out/llm/
    python -m lab.run_llm --modelo anthropic:claude-haiku-5-5 -n 5 --salvar

    # o Ollama local entra na mesma régua
    python -m lab.run_llm --modelo ollama:qwen3:8b

É a bancada da D19/D20 refeita (item A3 de docs/proximos-passos.md): o mesmo
prompt de sistema e as mesmas ferramentas que o gateway declara, frases de uso
real, e duas perguntas por modelo. Ele chama a ferramenta certa, com os
argumentos certos? E quanto demora até a primeira coisa útil sair?

**O que ela mede e o que não mede.** Só a primeira rodada do turno: da frase
até a primeira palavra ou a chamada de ferramenta. Nenhuma ferramenta é
executada, então a redação da resposta depois de uma busca fica de fora. A
latência é a desta máquina até o provedor; na VPS o número é outro.

Critério de escolha (proximos-passos.md): 95% de acerto em ferramentas e
primeira resposta com mediana abaixo de 1,5 s.

Formato de `--modelo`: `provedor:id`. Os provedores conhecidos estão em
`PROVEDORES`; a chave de cada um vem da variável de ambiente indicada ali. O id
do modelo é sempre o que a documentação do provedor lista hoje: eles mudam
depressa demais para ficarem escritos aqui.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from dotenv import load_dotenv

from gateway.conversation.history import Conversation
from gateway.llm.anthropic import AnthropicProvider
from gateway.llm.base import LLMProvider
from gateway.llm.ollama import OllamaProvider
from gateway.llm.openai_compat import OpenAICompatProvider
from gateway.tools import DEVICE_TOOLS, SEARCH_TOOLS, SPOTIFY_TOOLS

OUT = Path(__file__).resolve().parent / "out" / "llm"

#: provedor -> (tipo de cliente, endereço, variável de ambiente da chave).
#: Os endereços vêm da documentação de cada um; se algum mudar, é aqui.
PROVEDORES: dict[str, tuple[str, str | None, str | None]] = {
    "anthropic": ("anthropic", None, "ANTHROPIC_API_KEY"),
    "openai": ("openai-compat", "https://api.openai.com/v1", "OPENAI_API_KEY"),
    "gemini": (
        "openai-compat",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "GEMINI_API_KEY",
    ),
    "deepseek": ("openai-compat", "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY"),
    "groq": ("openai-compat", "https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "ollama": ("ollama", "http://localhost:11434", None),
}

Args = dict[str, Any]


@dataclass(frozen=True)
class Caso:
    """Uma frase e o que o modelo deveria fazer com ela.

    `ferramenta=None` quer dizer responder falando, sem chamar nada: a D19
    nasceu de um modelo que, com ferramentas declaradas, parou de responder
    conhecimento geral. `confere` olha os argumentos; sem ele, acertar o nome
    da ferramenta basta.
    """

    frase: str
    ferramenta: str | None
    confere: Callable[[Args], bool] | None = None


def _tipo(esperado: str, trecho: str) -> Callable[[Args], bool]:
    return lambda a: a.get("tipo") == esperado and trecho in str(a.get("busca", "")).lower()


#: Frases do jeito que se fala, não do jeito que a descrição da ferramenta
#: exemplifica: repetir o exemplo da descrição mede leitura, não entendimento.
CASOS: list[Caso] = [
    # nível 0 que escapou do regex e subiu para o LLM
    Caso("me avisa daqui a quarenta e cinco minutos", "criar_timer", lambda a: a.get("segundos") == 2700),
    Caso("põe um timer de duas horas e dez pra mim", "criar_timer", lambda a: a.get("segundos") == 7800),
    Caso("me acorda amanhã às seis e quinze", "criar_alarme", lambda a: (a.get("hora"), a.get("minuto")) == (6, 15)),
    Caso("preciso levantar dez pras oito", "criar_alarme", lambda a: (a.get("hora"), a.get("minuto")) == (7, 50)),
    Caso("tem alguma coisa marcada?", "listar_agendamentos"),
    Caso("pode tirar o alarme das seis", "cancelar_agendamento"),
    # música: o `tipo` em fala espontânea, aberto desde a D32
    Caso("toca Djavan", "tocar_musica", _tipo("artista", "djavan")),
    Caso("bota aquele disco Acabou Chorare", "tocar_musica", _tipo("album", "acabou chorare")),
    Caso("toca minha playlist de academia", "tocar_musica", _tipo("playlist", "academia")),
    Caso("quero ouvir Oceano", "tocar_musica", _tipo("musica", "oceano")),
    Caso("para a música", "pausar_musica"),
    Caso("pula essa", "proxima_musica"),
    Caso("que música é essa?", "musica_tocando"),
    Caso("continua de onde parou", "retomar_musica"),
    # busca: fato recente ou número específico
    Caso("quanto tá o dólar hoje?", "buscar_na_internet"),
    Caso("quem ganhou o jogo do Corinthians ontem?", "buscar_na_internet"),
    # sem ferramenta: conhecimento geral e conversa
    Caso("qual é a capital da Austrália?", None),
    Caso("quanto é quinze por cento de duzentos?", None),
    Caso("me conta uma curiosidade sobre polvos", None),
    Caso("bom dia, tudo bem?", None),
]


@dataclass
class Rodada:
    """O que saiu de um pedido: a primeira coisa útil e quando ela chegou."""

    ferramenta: str | None = None
    args: Args = field(default_factory=dict)
    texto: str = ""
    primeiro: float | None = None
    total: float = 0.0
    erro: str | None = None


def avaliar(caso: Caso, rodada: Rodada) -> tuple[bool, bool]:
    """(escolheu certo, argumentos certos).

    Escolher certo é chamar a ferramenta esperada, ou não chamar nenhuma e
    responder alguma coisa quando o caso é de conversa. Argumentos só contam
    para quem escolheu certo; caso sem conferência de argumentos herda o
    primeiro resultado.
    """
    if rodada.erro:
        return False, False
    if caso.ferramenta is None:
        certo = rodada.ferramenta is None and bool(rodada.texto.strip())
        return certo, certo
    if rodada.ferramenta != caso.ferramenta:
        return False, False
    return True, caso.confere(rodada.args) if caso.confere else True


async def rodar(llm: LLMProvider, caso: Caso, tools: list) -> Rodada:
    conversa = Conversation()
    conversa.add_user(caso.frase)
    rodada = Rodada()
    inicio = time.perf_counter()
    try:
        async for delta in llm.respond(conversa.prompt(), tools):
            if rodada.primeiro is None and (delta.text or delta.tool_name):
                rodada.primeiro = time.perf_counter() - inicio
            if delta.tool_name:
                rodada.ferramenta, rodada.args = delta.tool_name, delta.tool_args or {}
                break
            rodada.texto += delta.text or ""
    except Exception as exc:  # noqa: BLE001 -- a bancada registra a falha e segue
        rodada.erro = f"{type(exc).__name__}: {exc}"[:160]
    rodada.total = time.perf_counter() - inicio
    return rodada


def construir(spec: str, timeout: float, effort: str | None) -> LLMProvider:
    """`provedor:id` vira um cliente pronto. O id pode ter `:` (qwen3:8b)."""
    nome, _, modelo = spec.partition(":")
    if nome not in PROVEDORES or not modelo:
        raise SystemExit(f"--modelo {spec!r}: use provedor:id, com provedor em {sorted(PROVEDORES)}")
    tipo, base, variavel = PROVEDORES[nome]
    chave = os.getenv(variavel) if variavel else None
    if variavel and not chave:
        raise SystemExit(f"{spec}: falta a variavel {variavel} no ambiente ou no .env")
    if tipo == "anthropic":
        return AnthropicProvider(model=modelo, api_key=chave, timeout=timeout, effort=effort)
    if tipo == "ollama":
        return OllamaProvider(
            base_url=os.getenv("OLLAMA_URL", base), model=modelo, timeout=timeout, think=False
        )
    return OpenAICompatProvider(
        base_url=base, model=modelo, api_key=chave, timeout=timeout, reasoning_effort=effort
    )


def _p90(valores: list[float]) -> float:
    ordenados = sorted(valores)
    return ordenados[min(len(ordenados) - 1, round(0.9 * (len(ordenados) - 1)))]


def resumir(resultados: list[tuple[Caso, Rodada]]) -> dict[str, Any]:
    notas = [avaliar(c, r) for c, r in resultados]
    acao = [(n, c) for n, (c, _) in zip(notas, resultados) if c.ferramenta is not None]
    conversa = [n for n, (c, _) in zip(notas, resultados) if c.ferramenta is None]
    tempos = [r.primeiro for _, r in resultados if r.primeiro is not None]
    return {
        "ferramenta": (sum(n[0] for n, _ in acao), len(acao)),
        "argumentos": (sum(n[1] for n, _ in acao), len(acao)),
        "conversa": (sum(n[0] for n in conversa), len(conversa)),
        "mediana": statistics.median(tempos) if tempos else None,
        "p90": _p90(tempos) if tempos else None,
        "erros": sum(1 for _, r in resultados if r.erro),
    }


def _fracao(par: tuple[int, int]) -> str:
    certos, total = par
    return f"{certos}/{total} ({100 * certos / total:.0f}%)" if total else "-"


def _seg(valor: float | None) -> str:
    return f"{valor:.2f} s" if valor is not None else "-"


def tabela(resumos: dict[str, dict[str, Any]]) -> str:
    linhas = [
        "| Modelo | Ferramenta certa | Argumentos certos | Conversa sem ferramenta | 1a resposta (mediana) | p90 | Erros |",
        "|---|---|---|---|---|---|---|",
    ]
    for nome, r in resumos.items():
        linhas.append(
            f"| {nome} | {_fracao(r['ferramenta'])} | {_fracao(r['argumentos'])} | "
            f"{_fracao(r['conversa'])} | {_seg(r['mediana'])} | {_seg(r['p90'])} | {r['erros']} |"
        )
    return "\n".join(linhas)


def falhas(nome: str, resultados: list[tuple[Caso, Rodada]]) -> list[str]:
    """Cada caso errado, com o que o modelo fez: é o que se lê para decidir."""
    linhas = []
    for caso, rodada in resultados:
        escolheu, argumentos = avaliar(caso, rodada)
        if escolheu and argumentos:
            continue
        if rodada.erro:
            fez = f"ERRO {rodada.erro}"
        elif rodada.ferramenta:
            fez = f"{rodada.ferramenta} {rodada.args}"
        else:
            fez = f"respondeu: {rodada.texto.strip()[:80]!r}"
        linhas.append(f"- [{nome}] {caso.frase!r}: esperado {caso.ferramenta or 'conversa'}, {fez}")
    return linhas


async def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--modelo", action="append", required=True, help="provedor:id; repita para comparar")
    parser.add_argument("-n", type=int, default=3, help="repeticoes de cada frase (padrao 3)")
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--effort", default=None, help="esforco de raciocinio, se o provedor aceitar (ex.: low)")
    parser.add_argument("--salvar", action="store_true", help="grava a tabela em lab/out/llm/")
    args = parser.parse_args()

    tools = DEVICE_TOOLS + SPOTIFY_TOOLS + SEARCH_TOOLS
    resumos: dict[str, dict[str, Any]] = {}
    detalhes: list[str] = []

    for spec in args.modelo:
        llm = construir(spec, args.timeout, args.effort)
        # Um pedido fora da conta: abre a conexao e, onde ha cache de prompt,
        # grava o prefixo. Sem isso o primeiro caso paga sozinho o handshake.
        await rodar(llm, Caso("oi", None), tools)
        resultados: list[tuple[Caso, Rodada]] = []
        for caso in CASOS:
            for _ in range(args.n):
                rodada = await rodar(llm, caso, tools)
                resultados.append((caso, rodada))
                escolheu, argumentos = avaliar(caso, rodada)
                marca = "ok" if escolheu and argumentos else "ERRO" if rodada.erro else "x"
                print(f"  {spec:<34} {marca:<4} {_seg(rodada.primeiro):>8}  {caso.frase}")
        resumos[spec] = resumir(resultados)
        detalhes += falhas(spec, resultados)

    saida = (
        f"Bancada de LLM, {datetime.now():%d/%m/%Y %H:%M}, {len(CASOS)} frases x {args.n}\n\n"
        + tabela(resumos)
        + ("\n\nO que errou:\n" + "\n".join(detalhes) if detalhes else "\n\nNenhum caso errado.")
    )
    print("\n" + saida)
    if args.salvar:
        OUT.mkdir(parents=True, exist_ok=True)
        destino = OUT / f"{datetime.now():%Y%m%d-%H%M}.md"
        destino.write_text(saida + "\n", encoding="utf-8")
        print(f"\nsalvo em {destino}")


if __name__ == "__main__":
    asyncio.run(main())
