"""Lançar gasto por voz. **O modelo propõe, o código grava.**

O modelo só chega até a proposta. Quem confere o valor contra a frase original,
lê de volta por extenso, entende o "sim" e grava é este módulo, sem LLM no meio
(o desenho está em docs/proximos-passos.md). Nada é gravado sem um "sim" dado à
frase que acabou de ser lida, e nenhuma escrita é repetida sozinha: na dúvida ele
confere no app e, se não der, diz que não sabe.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from gateway.llm.base import Tool
from gateway.tools.dinheiro import (
    Conferencia,
    Confirmacao,
    StatusData,
    StatusValor,
    classificar_confirmacao,
    conferir_valor,
    data_por_extenso,
    extrair_valor,
    resolver_data,
    valor_por_extenso,
)
from gateway.tools.financas import _norm
from gateway.tools.mcp_client import (
    McpClient,
    McpError,
    McpNaoAutorizado,
    McpNaoEnviado,
)

log = logging.getLogger("ideraldinho.lancar")

FERRAMENTAS_PERMITIDAS = frozenset({"contexto", "buscar_gastos", "lancar_gasto", "remover_gasto"})

#: Quanto um "Confirma?" espera. Conta também o tempo de ele falar a pergunta.
PENDENCIA_S = 90
#: Por quanto tempo uma frase anterior ainda faz parte do mesmo pedido ("gastei
#: cinquenta no mercado" ... "no Nubank").
ASSUNTO_S = 180
DESFAZER_S = 24 * 3600
CONTEXTO_S = 600

LANCAR_TOOLS: list[Tool] = [
    Tool(
        name="propor_gasto",
        description=(
            "Prepara o lancamento de um gasto do Ideraldo no app de financas: 'gastei "
            "cinquenta no mercado', 'anota oitenta e sete no Outback ontem no Nubank'. Isto "
            "NAO lanca: o aparelho le de volta e pede confirmacao sozinho. Chame de novo, "
            "com tudo junto, quando a pessoa corrigir ou completar. Nunca diga que lancou."
        ),
        parameters={
            "type": "object",
            "properties": {
                "valor": {
                    "type": "number",
                    "description": "Em reais. Compra parcelada: o valor total.",
                },
                "local": {"type": "string", "description": "Loja ou do que foi: 'Outback', 'Mercado'."},
                "metodo": {
                    "type": "string",
                    "description": "Cartao ou forma de pagamento, SO se a pessoa disser: 'Nubank', 'pix'.",
                },
                "categoria": {"type": "string", "description": "So se a pessoa disser."},
                "data": {
                    "type": "string",
                    "description": "So se disser, com as palavras dela: 'ontem', 'sexta', 'dia 19'.",
                },
                "parcelas": {"type": "integer", "description": "So se for parcelado."},
            },
            "required": ["valor", "local"],
        },
    ),
    Tool(
        name="desfazer_ultimo_gasto",
        description=(
            "Apaga o ultimo gasto lancado por voz, depois de confirmar. Use para 'desfaz', "
            "'apaga o que voce lancou'. Nao serve para outros gastos."
        ),
        parameters={"type": "object", "properties": {}},
    ),
]
LANCAR_TOOL_NAMES = frozenset(t.name for t in LANCAR_TOOLS)

class _Recusou(McpError):
    """A ferramenta respondeu que nao fez. Pode ter falhado no meio: confere-se."""


_CHAMOU = re.compile(r"^\W*(?:[oóôeé]\s+)?(?:h?ideraldinh[oa])\b[\s,.!:;-]*", re.I)


@dataclass
class _Pendencia:
    tipo: str  # "gasto", "valor_alto", "duplicado", "desfazer"
    args: dict[str, Any]
    resumo: str
    frase: str
    marca: str
    expira: float


def _casar(dito: str, opcoes: list[dict[str, Any]], chave: str) -> list[dict[str, Any]]:
    """As opções que o nome dito pode ser. Exato ganha de pedaço."""
    alvo = _norm(dito)
    exatas = [o for o in opcoes if _norm(o[chave]) == alvo]
    if exatas:
        return exatas
    palavras = set(alvo.split()) - {"cartao", "no", "na", "de", "do", "da", "o", "a", "credito", "debito"}
    return [
        o
        for o in opcoes
        if alvo in _norm(o[chave]) or (palavras and palavras <= set(_norm(o[chave]).split()))
    ]


def _ou(nomes: list[str]) -> str:
    return nomes[0] if len(nomes) == 1 else ", ".join(nomes[:-1]) + " ou " + nomes[-1]


class Lancador:
    """Uma conversa sobre um gasto. Um por sessão: a pendência é de quem falou."""

    def __init__(
        self,
        mcp: McpClient,
        diario: str | Path,
        *,
        fuso: str = "America/Sao_Paulo",
        metodo_padrao: str = "",
        limite: Decimal = Decimal(500),
    ) -> None:
        self._mcp = mcp
        self._diario = Path(diario)
        self._fuso = fuso
        self._metodo_padrao = metodo_padrao.strip()
        self._limite = limite
        self._pendencia: _Pendencia | None = None
        self._falas: list[tuple[float, str]] = []
        self._contexto: tuple[float, dict[str, Any]] | None = None
        #: A última frase devolvida espera resposta.
        self.perguntou = False

    def _hoje(self) -> date:
        return datetime.now(ZoneInfo(self._fuso)).date()

    async def _chamar(self, nome: str, args: dict[str, Any]) -> dict[str, Any]:
        if nome not in FERRAMENTAS_PERMITIDAS:
            raise ValueError(f"{nome} nao e permitida")
        r = await self._mcp.call_tool(nome, args)
        if r.erro:
            log.warning("lancar: %s recusou: %s", nome, r.texto[:200])
            raise _Recusou("o app recusou")
        return r.estruturado or {}

    async def _ler_contexto(self) -> dict[str, Any]:
        if self._contexto is None or time.monotonic() - self._contexto[0] > CONTEXTO_S:
            self._contexto = (time.monotonic(), await self._chamar("contexto", {}))
        return self._contexto[1]

    # -- o que a pessoa disse ------------------------------------------------

    async def ouvir(self, frase: str) -> str | None:
        """A resposta, se `frase` responde a uma pendência. `None` = segue para o modelo.

        Chamado antes do LLM em todo turno. Só um "sim" ou um "não" inteiros são
        resposta; qualquer outra coisa derruba a pendência, e o modelo propõe de
        novo com a correção.
        """
        self.perguntou = False
        agora = time.monotonic()
        frase = _CHAMOU.sub("", frase).strip()
        self._falas = [(t, f) for t, f in self._falas if agora - t < ASSUNTO_S][-3:]
        self._falas.append((agora, frase))

        p, self._pendencia = self._pendencia, None
        if p is None or agora > p.expira:
            return None
        veredito = classificar_confirmacao(frase)
        if veredito is Confirmacao.NAO:
            self._falas.clear()
            return "Tá, não fiz nada."
        if p.tipo == "valor_alto":
            dito = extrair_valor(frase)
            if dito.status is StatusValor.OK and dito.valor == Decimal(str(p.args["valor"])):
                return await self._gravar(p)
            if veredito is Confirmacao.SIM:
                return self._perguntar(p, "Preciso ouvir o valor de novo pra lançar. Quanto foi?")
            return None
        if veredito is not Confirmacao.SIM:
            return None
        return await (self._apagar(p) if p.tipo == "desfazer" else self._gravar(p))

    def _perguntar(self, p: _Pendencia, frase: str) -> str:
        p.expira = time.monotonic() + PENDENCIA_S
        self._pendencia = p
        self.perguntou = True
        return frase

    def _duvida(self, frase: str) -> str:
        self.perguntou = True
        return frase

    # -- a proposta ----------------------------------------------------------

    async def executar(self, nome: str, args: dict[str, Any]) -> str:
        """Uma das `LANCAR_TOOLS`. Devolve a frase pronta. Nunca levanta."""
        self.perguntou = False
        self._pendencia = None
        try:
            if nome == "propor_gasto":
                return await self._propor(args)
            if nome == "desfazer_ultimo_gasto":
                return self._propor_desfazer()
            return f"falhou: ferramenta desconhecida {nome}"
        except McpNaoAutorizado:
            return "Perdi a autorização do Rui Finance. Preciso ser conectado de novo."
        except McpError as exc:
            log.warning("lancar: %s falhou: %s", nome, exc)
            return "Não consegui falar com o Rui Finance agora. Não lancei nada."
        except (KeyError, TypeError, ValueError, ArithmeticError):
            log.exception("lancar: formato inesperado")
            return "Me enrolei aqui e não lancei nada."

    def _valor_dito(self):
        """O valor na fala mais recente que tem algum: a correção ganha."""
        for _, frase in reversed(self._falas):
            achado = extrair_valor(frase)
            if achado.status is not StatusValor.NAO_ACHOU:
                return achado
        return extrair_valor("")

    async def _propor(self, args: dict[str, Any]) -> str:
        local = " ".join(str(args.get("local") or "").split())[:200]
        if not local:
            return self._duvida("Onde foi esse gasto?")
        if conferir_valor(self._valor_dito(), args.get("valor")) is not Conferencia.CONFERE:
            # Sem número na fala, ou diferente do que o modelo entendeu: não há
            # leitura de volta que salve um valor inventado. Pergunta.
            return self._duvida("Não peguei direito o valor. Quanto foi?")
        valor = Decimal(str(args["valor"])).quantize(Decimal("0.01"))

        quando = resolver_data(str(args.get("data") or ""), self._hoje())
        if quando.status is StatusData.FUTURA:
            return self._duvida("Esse dia ainda não chegou. Que dia foi?")
        if quando.status is not StatusData.OK or quando.data is None:
            return self._duvida("Não entendi o dia. Que dia foi?")

        contexto = await self._ler_contexto()
        metodos = contexto["metodosPagamento"]
        dito = str(args.get("metodo") or "").strip()
        achados = _casar(dito or self._metodo_padrao, metodos, "nome") if dito or self._metodo_padrao else metodos
        if len(achados) != 1:
            nomes = [m["nome"] for m in (achados or metodos)][:6]
            if not nomes:
                return "Não tem forma de pagamento cadastrada no Rui Finance."
            return self._duvida(("Não achei esse cartão. " if dito and not achados else "") + f"Foi no {_ou(nomes)}?")
        metodo = achados[0]

        final: dict[str, Any] = {
            "valor": float(valor),
            "local": local,
            "metodo_pagamento_id": metodo["id"],
            "data": quando.data.isoformat(),
        }
        extra = ""
        if args.get("categoria"):
            categorias = _casar(str(args["categoria"]), contexto["categorias"], "name")
            if len(categorias) == 1:
                final["categoria_id"] = categorias[0]["id"]
                extra = f", em {categorias[0]['name']}"
        marca = secrets.token_hex(3)
        parcelas = int(args.get("parcelas") or 1)
        if parcelas > 1:
            if parcelas > 120:
                return self._duvida("Em quantas vezes foi?")
            final["parcelas"] = parcelas
            extra += f", em {parcelas} vezes"
        else:
            final["observacoes"] = f"Por voz, no Ideraldinho ({marca})"

        resumo = (
            f"{valor_por_extenso(valor)} em {local}{extra}, no {metodo['nome']}, "
            f"{data_por_extenso(quando.data, self._hoje())}"
        )
        p = _Pendencia("gasto", final, resumo, self._falas[-1][1] if self._falas else "", marca, 0)
        if valor > self._limite:
            p.tipo = "valor_alto"
            return self._perguntar(p, f"Vou lançar {resumo}. É um valor alto: me repete quanto foi pra confirmar.")
        return self._perguntar(p, f"Vou lançar {resumo}. Confirma?")

    # -- a escrita -----------------------------------------------------------

    async def _gravar(self, p: _Pendencia) -> str:
        self._falas.clear()
        try:
            r = await self._chamar("lancar_gasto", p.args)
        except McpNaoAutorizado:
            return "Perdi a autorização do Rui Finance. Não lancei."
        except McpNaoEnviado:
            return "Não consegui falar com o Rui Finance. Não lancei."
        except McpError as exc:
            if getattr(exc, "nao_executou", False):
                return "O Rui Finance recusou. Não lancei."
            log.error("lancar: resultado desconhecido (%s); conferindo", exc)
            soube, achado = await self._conferir(p)
            if achado is None and soube and isinstance(exc, _Recusou):
                return "O Rui Finance recusou. Não lancei."
            if achado is None:
                self._anotar(p, None, "desconhecido")
                return "A conexão caiu bem na hora e eu não sei se lançou. Dá uma olhada no app antes de repetir."
            r = {"lancado": True, "id": achado}
        if r.get("lancado") is False:
            p.tipo = "duplicado"
            p.args["ignorar_duplicata"] = True
            return self._perguntar(p, "Já tem um gasto igual nesse dia. Lanço outro mesmo assim?")
        if not r.get("lancado"):
            self._anotar(p, None, "desconhecido")
            return "O Rui Finance respondeu estranho e eu não sei se lançou. Confere no app."
        self._anotar(p, r.get("id"), "lancado")
        return f"Lançado: {p.resumo}."

    async def _conferir(self, p: _Pendencia) -> tuple[bool, str | None]:
        """Se deu para conferir, e o id se entrou. A marca nas observações é única."""
        if "observacoes" not in p.args:
            return False, None
        try:
            r = await self._chamar("buscar_gastos", {"texto": p.args["local"], "limite": 50})
        except McpError:
            return False, None
        gastos = r.get("gastos") or []
        return True, next((g["id"] for g in gastos if p.marca in (g.get("observacoes") or "")), None)

    def _anotar(self, p: _Pendencia, id_: str | None, situacao: str) -> None:
        linha = {
            "em": int(time.time()), "situacao": situacao, "id": id_,
            "resumo": p.resumo, "args": p.args, "frase": p.frase,
        }
        try:
            fd = os.open(self._diario, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write(json.dumps(linha, ensure_ascii=False) + "\n")
        except OSError as exc:
            log.error("lancar: diario nao gravado: %s", exc)

    # -- desfazer ------------------------------------------------------------

    def _ultimo(self) -> dict[str, Any] | None:
        try:
            linhas = self._diario.read_text(encoding="utf-8").splitlines()
        except OSError:
            return None
        apagados = set()
        for linha in reversed(linhas):
            try:
                x = json.loads(linha)
            except ValueError:
                continue
            if x.get("situacao") == "apagado":
                apagados.add(x.get("id"))
            elif x.get("situacao") == "lancado" and x.get("id") not in apagados:
                return x if time.time() - x["em"] < DESFAZER_S else None
        return None

    def _propor_desfazer(self) -> str:
        x = self._ultimo()
        if x is None:
            return "Não lancei nada nas últimas 24 horas."
        if not x.get("id"):
            return "Esse foi parcelado, e parcelado só dá pra apagar pelo app."
        p = _Pendencia("desfazer", {"id": x["id"]}, x["resumo"], "", "", 0)
        return self._perguntar(p, f"Vou apagar {x['resumo']}. Confirma?")

    async def _apagar(self, p: _Pendencia) -> str:
        try:
            await self._chamar("remover_gasto", p.args)
        except McpNaoEnviado:
            return "Não consegui falar com o Rui Finance. Não apaguei."
        except McpError as exc:
            if isinstance(exc, _Recusou) or getattr(exc, "nao_executou", False):
                return "O Rui Finance não deixou apagar. Talvez já tenha saído."
            return "A conexão caiu e eu não sei se apagou. Confere no app."
        self._anotar(p, p.args["id"], "apagado")
        return "Apagado."
