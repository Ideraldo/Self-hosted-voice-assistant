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

import json
import logging
from typing import Any, AsyncIterator

import httpx

from gateway.llm.base import Delta, Message, Tool
from gateway.llm.openai_compat import ErroHTTP

log = logging.getLogger("ideraldinho.llm")

BASE_URL = "https://api.anthropic.com"

#: A versão do formato, não do modelo. A API exige o cabeçalho.
API_VERSION = "2023-06-01"

#: O teto da resposta, que a API exige em todo pedido. Uma resposta falada tem
#: duas ou três frases; o que consome o resto é o raciocínio, quando o modelo
#: decide raciocinar, e os argumentos de uma ferramenta.
MAX_TOKENS = 2048

#: Marca até onde o prefixo do pedido pode ser reaproveitado entre turnos.
CACHE = {"type": "ephemeral"}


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
            headers={
                "x-api-key": api_key or "",
                "anthropic-version": API_VERSION,
                "content-type": "application/json",
            },
        )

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
        payload = self._corpo(history, tools)

        # Bloco em andamento por índice: só os `tool_use` interessam aqui.
        chamadas: dict[int, dict[str, Any]] = {}
        terminou = False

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

                if tipo == "content_block_start":
                    bloco = evento.get("content_block") or {}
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

        # Sem `message_stop` o fluxo foi cortado no meio: meia chamada não se
        # executa, e meia resposta não se dá por inteira.
        if not terminou:
            raise RuntimeError("o fluxo terminou antes do fim da resposta")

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
