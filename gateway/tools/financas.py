"""Perguntas sobre as finanças, respondidas pelo Rui Finance via MCP.

**Só leitura.** Lançar, editar e apagar ficam de fora até existir a confirmação
fora do LLM (docs/proximos-passos.md): `FERRAMENTAS_DE_LEITURA` é a lista do que
este módulo pode chamar no servidor, e nada fora dela sai daqui.

O modelo não vê as ferramentas do servidor. Vê duas, com períodos e nomes do
jeito que se fala, e quem resolve data, filtra e **soma** é o código: um modelo
pequeno somando quarenta valores de cabeça erra, e o erro sai em voz alta com
cara de certo.
"""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from gateway.llm.base import Tool
from gateway.tools.dinheiro import data_por_extenso, valor_por_extenso
from gateway.tools.mcp_client import McpClient, McpError, McpNaoAutorizado

log = logging.getLogger("ideraldinho.financas")

FERRAMENTAS_DE_LEITURA = frozenset({"resumo_do_mes", "buscar_gastos"})

#: O máximo que `buscar_gastos` devolve por chamada.
LIMITE_DA_BUSCA = 100

#: Um mês com mais gastos que o limite é lido em fatias de valor.
FAIXAS = ((None, 20), (20.01, 50), (50.01, 100), (100.01, None))

MESES = (
    "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro"
).split()

_PERIODO = (
    "Mande como a pessoa falou, sem calcular data: 'este mes', 'mes passado', "
    "'novembro', '2026-11'"
)

FINANCAS_TOOLS: list[Tool] = [
    Tool(
        name="resumo_das_financas",
        description=(
            "Situacao do mes nas financas do Ideraldo: orcamento, quanto ja gastou, "
            "quanto ainda pode gastar, projecao ate o fim do mes, vale-refeicao e "
            "outras fontes, metas por categoria e investimentos. Use para 'quanto eu "
            "ainda posso gastar', 'como estao minhas financas', 'to dentro do "
            "orcamento', 'quanto guardei'. So consulta: nao lanca nem apaga nada."
        ),
        parameters={
            "type": "object",
            "properties": {
                "mes": {"type": "string", "description": f"{_PERIODO}. Omita para o mes atual."}
            },
        },
    ),
    Tool(
        name="consultar_gastos",
        description=(
            "Soma e lista os gastos do Ideraldo num periodo, no total ou so de uma "
            "categoria ou lugar. Use para 'quanto gastei com mercado', 'quanto foi de "
            "Uber mes passado', 'o que comprei ontem', 'qual meu maior gasto', 'em que "
            "eu mais gasto'. O total ja vem somado: nunca some por conta propria. So "
            "consulta: nao lanca nem apaga nada."
        ),
        parameters={
            "type": "object",
            "properties": {
                "periodo": {
                    "type": "string",
                    "description": (
                        f"{_PERIODO}, 'hoje', 'ontem', 'esta semana', 'ultimos 30 dias'. "
                        "Omita para o mes atual."
                    ),
                },
                "busca": {
                    "type": "string",
                    "description": (
                        "Categoria ou lugar, so o nome: 'mercado', 'Uber', 'iFood'. "
                        "Omita para todos os gastos."
                    ),
                },
                "ordem": {
                    "type": "string",
                    "enum": ["recentes", "maiores"],
                    "description": "Quais mostrar primeiro. O padrao e recentes.",
                },
            },
        },
    ),
]

FINANCAS_TOOL_NAMES = frozenset(t.name for t in FINANCAS_TOOLS)

#: Vai no fim do material, e não no prompt do sistema: só pesa quando é usada.
COMO_FALAR = (
    "Responda so o que foi perguntado, em uma ou duas frases, copiando os valores em "
    "palavras como estao acima. Nao leia a lista toda nem de conselho sem pedirem."
)


class PeriodoInvalido(ValueError):
    pass


def _norm(texto: object) -> str:
    sem = unicodedata.normalize("NFKD", str(texto or "").lower())
    return " ".join("".join(c for c in sem if not unicodedata.combining(c)).split())


def falar_valor(valor: object) -> str:
    """Um valor pronto para a voz: em palavras e sem centavos a partir de dez reais."""
    try:
        v = Decimal(str(valor))
        if not v.is_finite():
            raise ValueError
    except (ArithmeticError, ValueError):
        return "valor desconhecido"
    casas = Decimal("1") if abs(v) >= 10 else Decimal("0.01")
    v = v.quantize(casas, rounding=ROUND_HALF_UP)
    if v == 0:
        return "zero reais"
    try:
        return ("menos " if v < 0 else "") + valor_por_extenso(abs(v))
    except ValueError:  # acima do que `dinheiro` escreve por extenso
        return f"{v:.0f} reais"


def _mes(ano: int, mes: int, delta: int = 0) -> str:
    total = ano * 12 + mes - 1 + delta
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def nome_do_mes(mes: str) -> str:
    ano, numero = mes.split("-")
    return f"{MESES[int(numero) - 1].replace('marco', 'março')} de {ano}"


def resolver_mes(texto: str | None, hoje: date) -> str:
    """O mês dito, como "yyyy-mm". Levanta `PeriodoInvalido` quando não entende."""
    t = _norm(texto)
    if achado := re.search(r"\b(\d{4})-(\d{1,2})\b", t):
        if 1 <= int(achado[2]) <= 12:
            return _mes(int(achado[1]), int(achado[2]))
        raise PeriodoInvalido(texto)
    for i, nome in enumerate(MESES, 1):
        if re.search(rf"\b{nome}\b", t):
            ano = re.search(r"\b(20\d\d)\b", t)
            if ano:
                return _mes(int(ano[1]), i)
            # "Novembro" sem ano é o que passou por último, e não o que vem.
            return _mes(hoje.year - (i > hoje.month), i)
    if re.search(r"\b(ano|anos|meses)\b", t):
        # "Ano passado" cairia no "passado" abaixo e viraria um mês, calado.
        raise PeriodoInvalido(texto)
    if re.search(r"\bretrasado\b", t):
        return _mes(hoje.year, hoje.month, -2)
    if re.search(r"\b(passado|anterior|ultimo)\b", t):
        return _mes(hoje.year, hoje.month, -1)
    if re.search(r"\b(proximo|que vem)\b", t):
        return _mes(hoje.year, hoje.month, 1)
    if not t or t in ("mes", "atual", "agora") or re.search(
        r"\b(este|esse|deste|desse|neste|nesse) mes|mes atual", t
    ):
        return _mes(hoje.year, hoje.month)
    raise PeriodoInvalido(texto)


def resolver_dias(texto: str | None, hoje: date) -> tuple[date, date, str] | None:
    """Um período de dias soltos, ou `None` quando o que foi dito é um mês."""
    t = _norm(texto)
    if t == "hoje":
        return hoje, hoje, "hoje"
    if t == "anteontem":
        return hoje - timedelta(2), hoje - timedelta(2), "anteontem"
    if t == "ontem":
        return hoje - timedelta(1), hoje - timedelta(1), "ontem"
    segunda = hoje - timedelta(hoje.weekday())
    if "semana" in t:
        if re.search(r"\b(passada|anterior|ultima)\b", t):
            return segunda - timedelta(7), segunda - timedelta(1), "na semana passada"
        return segunda, hoje, "nesta semana, de segunda ate hoje"
    if achado := re.search(r"\b(\d{1,2}) dias\b", t):
        dias = max(1, min(int(achado[1]), 60))
        return hoje - timedelta(dias - 1), hoje, f"nos ultimos {dias} dias"
    if achado := re.search(r"\b(\d{4}-\d{2}-\d{2})\b", t):
        try:
            dia = date.fromisoformat(achado[1])
        except ValueError:
            raise PeriodoInvalido(texto) from None
        return dia, dia, f"no dia {dia.day}"
    return None


class Financas:
    """O Rui Finance visto de quem pergunta. Não conhece nenhuma escrita."""

    def __init__(self, mcp: McpClient, fuso: str = "America/Sao_Paulo") -> None:
        self._mcp = mcp
        self._fuso = fuso

    def hoje(self) -> date:
        return datetime.now(ZoneInfo(self._fuso)).date()

    async def _ler(self, nome: str, args: dict[str, Any]) -> dict[str, Any]:
        if nome not in FERRAMENTAS_DE_LEITURA:
            raise ValueError(f"{nome} nao e ferramenta de leitura")
        r = await self._mcp.call_tool(nome, args)
        if r.erro or r.estruturado is None:
            log.warning("financas: %s recusou: %s", nome, r.texto[:200])
            raise McpError("o app recusou a consulta")
        return r.estruturado

    async def resumo(self, mes: str) -> dict[str, Any]:
        return await self._ler("resumo_do_mes", {"mes": mes})

    async def gastos_do_mes(self, mes: str) -> tuple[list[dict[str, Any]], bool]:
        """Os gastos da competência, e se a lista está completa."""
        base = {"mes": mes, "limite": LIMITE_DA_BUSCA}
        lista = (await self._ler("buscar_gastos", base)).get("gastos") or []
        if len(lista) < LIMITE_DA_BUSCA:
            return lista, True
        partes = await asyncio.gather(
            *(
                self._ler(
                    "buscar_gastos",
                    base
                    | ({"valor_min": a} if a is not None else {})
                    | ({"valor_max": b} if b is not None else {}),
                )
                for a, b in FAIXAS
            )
        )
        fatias = [p.get("gastos") or [] for p in partes]
        unicos = {g["id"]: g for f in fatias for g in f}
        completo = all(len(f) < LIMITE_DA_BUSCA for f in fatias)
        return sorted(unicos.values(), key=lambda g: g["data"], reverse=True), completo

    async def gastos_dos_dias(self, de: date, ate: date) -> tuple[list[dict[str, Any]], bool]:
        """Compra no cartão depois do fechamento conta no mês seguinte: busca-se nele também."""
        meses = [_mes(de.year, de.month)]
        while meses[-1] < _mes(ate.year, ate.month, 1):
            ano, numero = map(int, meses[-1].split("-"))
            meses.append(_mes(ano, numero, 1))
        partes = [await self.gastos_do_mes(meses[0])]
        partes += await asyncio.gather(*(self.gastos_do_mes(m) for m in meses[1:]))
        unicos = {
            g["id"]: g
            for lista, _ in partes
            for g in lista
            if de.isoformat() <= g["data"] <= ate.isoformat()
        }
        return (
            sorted(unicos.values(), key=lambda g: g["data"], reverse=True),
            all(completo for _, completo in partes),
        )


def filtrar(gastos: list[dict[str, Any]], busca: str) -> tuple[list[dict[str, Any]], str]:
    """Os gastos da categoria ou do lugar dito, e o que casou.

    A categoria vem primeiro: "mercado" é a categoria, e não o Mercado Livre.
    """
    alvo = _norm(busca)
    categorias = {_norm(g.get("categoria")): g["categoria"] for g in gastos if g.get("categoria")}
    # "restaurante" casa "Restaurantes", e "mercados" casa "Mercado".
    nomes = [n for n in categorias if n == alvo] or [
        n for n in categorias if re.search(rf"\b{re.escape(alvo.rstrip('s'))}", n)
    ]
    if nomes:
        achados = [g for g in gastos if _norm(g.get("categoria")) in nomes]
        return achados, "na categoria " + " e ".join(categorias[n] for n in nomes)
    junto = alvo.replace(" ", "")
    achados = [g for g in gastos if junto in _norm(g.get("local")).replace(" ", "")]
    return achados, f"em lugares com o nome {busca}"


def _soma(gastos: list[dict[str, Any]]) -> Decimal:
    return sum((Decimal(str(g["valor"])) for g in gastos), Decimal(0))


def _linha(g: dict[str, Any], hoje: date) -> str:
    dia = date.fromisoformat(g["data"][:10])
    if dia <= hoje:
        quando = data_por_extenso(dia, hoje)
    else:
        quando = f"ainda vai cair, dia {dia.day} de {MESES[dia.month - 1]}"
    extra = f", {g['categoria']}" if g.get("categoria") else ""
    extra += f", parcela {g['parcela'].replace('/', ' de ')}" if g.get("parcela") else ""
    return f"- {g.get('local') or 'sem nome'}: {falar_valor(g['valor'])}{extra}, {quando}"


def formatar_gastos(
    gastos: list[dict[str, Any]], *, quando: str, busca: str, ordem: str, completo: bool, hoje: date
) -> str:
    onde = ""
    if busca:
        todos = gastos
        gastos, onde = filtrar(todos, busca)
        if not gastos:
            existentes = sorted({g["categoria"] for g in todos if g.get("categoria")})
            dica = f" Categorias com gasto no periodo: {', '.join(existentes)}." if existentes else ""
            return f"Nenhum gasto de {busca} {quando}.{dica}\n{COMO_FALAR}"
    if not gastos:
        return f"Nenhum gasto lancado {quando}.\n{COMO_FALAR}"

    futuros = [g for g in gastos if g["data"][:10] > hoje.isoformat()]
    linhas = [
        f"Gastos {quando}{' ' + onde if onde else ''}: {falar_valor(_soma(gastos))} no total, "
        f"em {len(gastos)} lancamento(s)."
    ]
    if futuros:
        linhas.append(
            f"Desse total, {falar_valor(_soma(futuros))} sao parcelas e contas que ainda vao cair."
        )
    if not completo:
        linhas.append("ATENCAO: sao gastos demais e a soma esta incompleta; diga que e aproximada.")
    if not busca:
        por_categoria: dict[str, list[dict[str, Any]]] = {}
        for g in gastos:
            por_categoria.setdefault(g.get("categoria") or "sem categoria", []).append(g)
        maiores = sorted(((_soma(v), k) for k, v in por_categoria.items()), reverse=True)[:6]
        linhas.append("Por categoria: " + "; ".join(f"{k}, {falar_valor(v)}" for v, k in maiores) + ".")
    if ordem == "maiores":
        mostrar = sorted(gastos, key=lambda g: g["valor"], reverse=True)
        linhas.append("Os maiores:")
    else:
        # O que ainda vai cair não é o "último gasto".
        mostrar = [g for g in gastos if g not in futuros] or gastos
        linhas.append("Os mais recentes:")
    linhas += [_linha(g, hoje) for g in mostrar[:8]]
    return "\n".join([*linhas, COMO_FALAR])


def formatar_resumo(r: dict[str, Any], mes: str, hoje: date) -> str:
    p = r["projection"]
    v = falar_valor
    linhas = [f"Financas de {nome_do_mes(mes)}."]
    if r.get("hasBudget"):
        linhas += [
            f"Orcamento: {v(r['effectiveBudget'])}. Gasto: {v(p['spent'])}. "
            f"Resta: {v(p['remainingBudget'])}.",
            f"Livre para gastar, ja separando a meta de investimento: {v(p['remainingSpendable'])}.",
        ]
    else:
        linhas.append(f"Sem orcamento definido no app. Gasto: {v(p['spent'])}.")
    if mes == _mes(hoje.year, hoje.month):
        linhas.append(
            f"Dia {p['daysElapsed']} de {p['daysInMonth']}, {p['paceStatus']}. "
            f"Projecao ate o fim do mes: {v(p['projectedTotalSpend'])}. "
            f"Parcelas e contas fixas ainda por vir: {v(p['knownFutureCommitted'])}."
        )
    for s in r.get("sources") or []:
        linhas.append(f"{s['name']}: gastou {v(s['spent'])}, resta {v(s['remaining'])}.")
    inv = r.get("investment") or {}
    if inv:
        linhas.append(
            f"Investimento no mes: {v(inv['investedThisMonth'])}, "
            f"meta de {v(inv['monthlyGoal'])}."
        )
        for c in inv.get("caixinhas") or []:
            linhas.append(
                f"- Caixinha {c['name']}: {v(c['monthInvested'])} no mes, "
                f"{v(c['accumulated'])} acumulados."
            )
    metas = r.get("spendingGoals") or []
    if metas:
        linhas.append("Metas de gasto:")
        for g in metas:
            falta = (
                f"passou {v(-g['remaining'])}" if g["remaining"] < 0 else f"resta {v(g['remaining'])}"
            )
            linhas.append(f"- {g['name']}: gastou {v(g['spent'])} de {v(g['limit'])}, {falta}.")
    return "\n".join([*linhas, COMO_FALAR])


async def executar_financas(financas: Financas | None, name: str, args: dict) -> str:
    """Executa e devolve material para o modelo redigir. Nunca levanta."""
    if financas is None:
        return "falhou: o app de financas nao esta conectado"
    try:
        hoje = financas.hoje()
        if name == "resumo_das_financas":
            mes = resolver_mes(args.get("mes"), hoje)
            return formatar_resumo(await financas.resumo(mes), mes, hoje)
        if name != "consultar_gastos":
            return f"falhou: ferramenta desconhecida {name}"

        periodo = args.get("periodo")
        dias = resolver_dias(periodo, hoje)
        if dias:
            gastos, completo = await financas.gastos_dos_dias(dias[0], dias[1])
            quando = dias[2]
        else:
            mes = resolver_mes(periodo, hoje)
            gastos, completo = await financas.gastos_do_mes(mes)
            quando = f"em {nome_do_mes(mes)}"
        return formatar_gastos(
            gastos,
            quando=quando,
            busca=str(args.get("busca") or "").strip(),
            ordem=str(args.get("ordem") or ""),
            completo=completo,
            hoje=hoje,
        )
    except PeriodoInvalido as exc:
        return f"falhou: nao entendi o periodo {exc}; eu so sei olhar um mes ou alguns dias por vez"
    except McpNaoAutorizado:
        log.error("financas: autorizacao perdida; rode de novo o ligar-financas no computador")
        return "falhou: perdi a autorizacao do Rui Finance e o Ideraldo precisa me conectar de novo"
    except McpError as exc:
        log.warning("financas: %s falhou: %s", name, exc)
        return "falhou: nao consegui falar com o Rui Finance agora"
    except (KeyError, TypeError, ValueError):
        # O formato do app mudou. O valor não vai para o log: é dado financeiro.
        log.exception("financas: resposta em formato inesperado")
        return "falhou: o Rui Finance respondeu de um jeito que eu nao entendi"
