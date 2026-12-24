"""Provedor nativo da API da Anthropic (Messages), em httpx puro.

A Anthropic tem um endpoint no formato da OpenAI, e o `openai_compat` fala com
ele. Este cliente existe pelo que aquele caminho não entrega: lá não há cache de
prompt, o esforço de raciocínio é ignorado, e a própria documentação o descreve
como caminho de teste. Para um aparelho de voz as duas coisas pesam: o prompt de
sistema e as vinte ferramentas são os mesmos em todo turno (o cache corta o
custo e a espera deles), e raciocínio a mais é silêncio antes da primeira frase.

O formato difere do da OpenAI em quatro pontos, e são eles que este arquivo
resolve:

- o prompt de sistema sai da lista de mensagens e vira um campo próprio;
- chamada de ferramenta e resultado são **blocos** dentro da mensagem, não
  mensagens de tipos especiais; o resultado volta numa mensagem `user`;
- as mensagens têm que alternar `user` e `assistant`, então vizinhas do mesmo
  papel são fundidas;
- o fluxo é uma sequência de eventos tipados, e os argumentos da ferramenta
  chegam em pedaços de texto JSON.

Sem SDK, pelo mesmo motivo do resto do gateway (D15).

**Nada aqui rodou contra a API de verdade.** O formato vem da documentação; a
prova é a bancada (`lab/run_llm.py`), com chave.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from typing import Any, AsyncIterator

import httpx

from gateway.custos import LimiteDeGasto
from gateway.llm.base import Delta, Message, Tool
from gateway.llm.openai_compat import ErroHTTP
from gateway.metricas import metricas, turno_atual

log = logging.getLogger("ideraldinho.llm")

BASE_URL = "https://api.anthropic.com"

#: A versão do formato, não do modelo. A API exige o cabeçalho.
API_VERSION = "2023-06-01"

#: O teto da resposta, que a API exige em todo pedido. Uma resposta falada tem
#: duas ou três frases; o que consome o resto é o raciocínio, quando o modelo
#: decide raciocinar, e os argumentos de uma ferramenta.
MAX_TOKENS = 2048

#: Marca até onde o prefixo do pedido pode ser reaproveitado entre turnos. Uma
#: hora, e não os cinco minutos do padrão: quem fala com um aparelho de mesa de
#: vez em quando encontrava o cache sempre vencido.
CACHE = {"type": "ephemeral", "ttl": "1h"}

#: Quanto uma conexão parada fica guardada. O padrão do httpx é cinco segundos,
#: menos que o intervalo entre duas falas: todo turno refazia o TLS. Se o outro
#: lado fechar antes, o httpx percebe e abre outra.
CONEXAO_PARADA_S = 600.0

#: Usado há menos que isto, não há o que aquecer.
QUENTE_S = 45.0


#: Contador da API para o nome usado aqui.
CONTADORES = (
    ("input_tokens", "entrada"),
    ("cache_read_input_tokens", "cache_lido"),
    ("cache_creation_input_tokens", "cache_escrito"),
    ("output_tokens", "saida"),
)


def _somar_entrada(uso: dict[str, int]) -> dict[str, int]:
    """A API conta a entrada **sem** o cache; aqui `entrada` é o pedido inteiro."""
    return {**uso, "entrada": sum(uso.get(k, 0) for k in ("entrada", "cache_lido", "cache_escrito"))}


def _versao(corpo: dict[str, Any]) -> str:
    """Código curto do prompt e das ferramentas: muda se uma vírgula mudar."""
    fixo = json.dumps([corpo.get("system"), corpo.get("tools")], sort_keys=True)
    return hashlib.sha256(fixo.encode()).hexdigest()[:7]


def _blocos(message: Message) -> list[dict[str, Any]]:
    """Uma mensagem do histórico como blocos de conteúdo."""
    if message.role == "tool":
        return [
            {
                "type": "tool_result",
                "tool_use_id": message.tool_call_id,
                "content": message.content,
            }
        ]
    blocos: list[dict[str, Any]] = []
    # Bloco de texto vazio é recusado: a mensagem que só pede ferramenta vai
    # sem bloco de texto nenhum.
    if message.content:
        blocos.append({"type": "text", "text": message.content})
    for c in message.tool_calls or []:
        blocos.append(
            {
                "type": "tool_use",
                "id": c["id"],
                "name": c["function"]["name"],
                "input": c["function"]["arguments"] or {},
            }
        )
    return blocos


def _converter(history: list[Message]) -> tuple[str, list[dict[str, Any]]]:
    """O histórico comum no formato da Anthropic: (sistema, mensagens).

    O resultado de ferramenta vira mensagem `user`, e é isso que obriga a
    fusão: "resultado da busca" seguido de "nova pergunta" seriam duas `user`
    vizinhas, e a API quer papéis alternados.
    """
    sistema: list[str] = []
    mensagens: list[dict[str, Any]] = []
    for m in history:
        if m.role == "system":
            sistema.append(m.content)
            continue
        papel = "assistant" if m.role == "assistant" else "user"
        blocos = _blocos(m)
        if not blocos:
            continue
        if mensagens and mensagens[-1]["role"] == papel:
            mensagens[-1]["content"].extend(blocos)
        else:
            mensagens.append({"role": papel, "content": blocos})
    return "\n\n".join(sistema), mensagens


class AnthropicProvider:
    def __init__(
        self,
        model: str,
        api_key: str | None,
        base_url: str | None = None,
        timeout: float = 120.0,
        effort: str | None = None,
        temperature: float | None = None,
        extra_body: dict[str, Any] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = (base_url or BASE_URL).rstrip("/") + "/v1/messages"
        self._model = model
        self._api_key = api_key
        # Como no `openai_compat`: só vai no pedido o que foi configurado. O
        # `extra_body` entra por último e pode trocar qualquer coisa, inclusive
        # o `max_tokens` e a configuração de raciocínio, que mudam de uma
        # geração de modelo para outra mais depressa do que este arquivo.
        self._opcoes: dict[str, Any] = {"max_tokens": MAX_TOKENS}
        if effort:
            self._opcoes["output_config"] = {"effort": effort}
        if temperature is not None:
            self._opcoes["temperature"] = temperature
        self._opcoes.update(extra_body or {})
        self._client = httpx.AsyncClient(
            timeout=timeout,
            transport=transport,
            limits=httpx.Limits(keepalive_expiry=CONEXAO_PARADA_S),
            headers={
                "x-api-key": api_key or "",
                "anthropic-version": API_VERSION,
                "content-type": "application/json",
            },
        )
        # O começo do último pedido (ferramentas e sistema), para aquecer com o
        # mesmo prefixo que o próximo vai usar.
        self._prefixo: dict[str, Any] | None = None
        self._usado_em = float("-inf")
        self._aquece = True

    async def aquecer(
        self, history: list[Message] | None = None, tools: list[Tool] | None = None
    ) -> None:
        """Abre a conexão e guarda o prefixo no cache, sem gerar resposta.

        Chamado quando a pessoa ainda está sendo transcrita: o segundo e pouco
        do Whisper paga o que o modelo pagaria depois. `max_tokens: 0` é o
        pedido que a API oferece para isto. Nunca levanta: aquecer é favor.
        """
        if history is not None:
            corpo = self._corpo(history, tools or [])
            self._prefixo = {k: corpo[k] for k in ("system", "tools") if k in corpo}
        agora = time.monotonic()
        if metricas.estourou():
            return
        if not self._aquece or self._prefixo is None or agora - self._usado_em < QUENTE_S:
            return
        self._usado_em = agora
        corpo = {
            "model": self._model,
            **self._opcoes,
            **self._prefixo,
            "messages": [{"role": "user", "content": "oi"}],
            "max_tokens": 0,
        }
        try:
            r = await self._client.post(self._url, json=corpo, timeout=10.0)
        except (httpx.HTTPError, asyncio.TimeoutError) as exc:
            log.info("nao consegui aquecer o modelo: %r", exc)
            return
        if 400 <= r.status_code < 500 and r.status_code != 429:
            # Recusa é para sempre: insistir gastaria uma ida por fala.
            self._aquece = False
            log.warning("o modelo nao aceita aquecimento: %s", self._sem_chave(r.text[:300]))
        elif r.status_code < 400:
            ms = (time.monotonic() - agora) * 1000
            log.info("modelo aquecido em %.0f ms", ms)
            contas = r.json().get("usage") or {}
            uso = _somar_entrada({para: contas[de] for de, para in CONTADORES if contas.get(de) is not None})
            metricas.llm(self._model, "aquecer", uso, ms, None, prompt=_versao(corpo))

    def _sem_chave(self, texto: str) -> str:
        return texto.replace(self._api_key, "***") if self._api_key else texto

    def _corpo(self, history: list[Message], tools: list[Tool]) -> dict[str, Any]:
        sistema, mensagens = _converter(history)
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": mensagens,
            "stream": True,
            **self._opcoes,
        }
        if tools:
            payload["tools"] = [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.parameters or {"type": "object", "properties": {}},
                }
                for t in tools
            ]
        # A API monta o prefixo na ordem ferramentas, sistema, mensagens. Uma
        # marca no fim do sistema cobre as duas partes que não mudam de um
        # turno para o outro; o histórico, que muda, fica de fora. Prompt curto
        # demais para o mínimo do modelo simplesmente não é guardado, sem erro.
        if sistema:
            payload["system"] = [{"type": "text", "text": sistema, "cache_control": CACHE}]
        elif tools:
            payload["tools"][-1]["cache_control"] = CACHE
        return payload

    async def respond(
        self,
        history: list[Message],
        tools: list[Tool],
    ) -> AsyncIterator[Delta]:
        # Antes de sair o pedido: depois, o dinheiro já foi.
        if metricas.estourou():
            raise LimiteDeGasto("limite de gasto do dia")
        turno, comeco, contado, parou = turno_atual.get(), time.monotonic(), False, None

        payload = self._corpo(history, tools)
        self._prefixo = {k: payload[k] for k in ("system", "tools") if k in payload}
        self._usado_em = time.monotonic()
        uso: dict[str, int] = {}
        pensando_desde = 0.0

        def contar(fim: str | None) -> None:
            nonlocal contado
            if contado or "entrada" not in uso:
                return
            contado = True
            metricas.llm(
                self._model, "conversa", _somar_entrada(uso), (time.monotonic() - comeco) * 1000,
                turno, prompt=_versao(payload), fim=fim,
            )

        # Bloco em andamento por índice: só os `tool_use` interessam aqui.
        chamadas: dict[int, dict[str, Any]] = {}
        terminou = False

        try:
            async with self._client.stream("POST", self._url, json=payload) as response:
                if response.status_code >= 400:
                    corpo = (await response.aread()).decode("utf-8", "replace")
                    trecho = self._sem_chave(" ".join(corpo.split())[:300])
                    raise ErroHTTP(
                        response.status_code,
                        f"HTTP {response.status_code} de {self._url}: {trecho}",
                    )

                async for line in response.aiter_lines():
                    # O tipo do evento vem repetido dentro do JSON, então a linha
                    # `event:` não precisa ser lida.
                    if not line.startswith("data:"):
                        continue
                    evento = json.loads(line[5:].strip())
                    tipo = evento.get("type")

                    if tipo == "error":
                        # Erro depois do 200 (sobrecarga, por exemplo): o fluxo já
                        # tinha começado.
                        raise RuntimeError(
                            self._sem_chave(f"erro no fluxo: {evento.get('error')}"[:300])
                        )

                    if tipo in ("message_start", "message_delta"):
                        # `message_start` traz a entrada; `message_delta`, o total
                        # final da saída.
                        contas = evento.get("usage") or (evento.get("message") or {}).get("usage") or {}
                        parou = (evento.get("delta") or {}).get("stop_reason") or parou
                        for de, para in CONTADORES:
                            if contas.get(de) is not None:
                                uso[para] = contas[de]

                    elif tipo == "content_block_stop" and pensando_desde:
                        ms = round((time.monotonic() - pensando_desde) * 1000)
                        uso["pensou_ms"] = uso.get("pensou_ms", 0) + max(ms, 1)
                        pensando_desde = 0.0

                    elif tipo == "content_block_start":
                        bloco = evento.get("content_block") or {}
                        if bloco.get("type") in ("thinking", "redacted_thinking"):
                            pensando_desde = time.monotonic()
                        if bloco.get("type") == "tool_use":
                            chamadas[evento.get("index", len(chamadas))] = {
                                "id": bloco.get("id"),
                                "name": bloco.get("name"),
                                "arguments": "",
                            }
                        # Bloco `text` pode já trazer texto; `thinking` é rascunho.
                        elif bloco.get("type") == "text" and bloco.get("text"):
                            yield Delta(text=bloco["text"])

                    elif tipo == "content_block_delta":
                        delta = evento.get("delta") or {}
                        # Só `text_delta` vira fala. `thinking_delta` e
                        # `signature_delta` são rascunho, e rascunho não vira fala
                        # (D20).
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield Delta(text=delta["text"])
                        elif delta.get("type") == "input_json_delta":
                            chamada = chamadas.get(evento.get("index"))
                            if chamada is not None:
                                chamada["arguments"] += delta.get("partial_json") or ""

                    elif tipo == "message_stop":
                        terminou = True
        except BaseException:
            # Interrompida, a resposta é cobrada do mesmo jeito. A saída aqui é a
            # que a API já tinha contado, menor que a real.
            contar("interrompida")
            raise

        # Sem `message_stop` o fluxo foi cortado no meio: meia chamada não se
        # executa, e meia resposta não se dá por inteira.
        if not terminou:
            contar("cortada")
            raise RuntimeError("o fluxo terminou antes do fim da resposta")

        contar(parou)
        if "entrada" in uso:
            yield Delta(uso=_somar_entrada(uso))

        if not chamadas:
            return
        if len(chamadas) > 1:
            # A sessão executa uma ferramenta por rodada; ver o mesmo trecho no
            # `openai_compat`.
            log.warning(
                "modelo pediu %d ferramentas de uma vez; so a primeira e executada: %s",
                len(chamadas),
                [c["name"] for _, c in sorted(chamadas.items())],
            )
        yield self._chamada(chamadas[min(chamadas)])

    @staticmethod
    def _chamada(chamada: dict[str, Any]) -> Delta:
        """A chamada completa vira um Delta, ou um erro, se não fechar."""
        try:
            # Ferramenta sem parâmetro chega com texto vazio, não com `{}`.
            args = json.loads(chamada["arguments"] or "{}")
        except ValueError as exc:
            raise ValueError(
                f"argumentos invalidos para {chamada['name']}: {chamada['arguments'][:120]!r}"
            ) from exc
        if not chamada["name"] or not isinstance(args, dict):
            raise ValueError(f"chamada de ferramenta malformada: {chamada!r}"[:200])
        return Delta(tool_name=chamada["name"], tool_args=args, tool_call_id=chamada["id"])
