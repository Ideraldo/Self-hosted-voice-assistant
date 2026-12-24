"""Conversa de verdade com o Ideraldinho, para ouvir se ele parece gente.

    # dentro do contêiner, com o modelo e as chaves do gateway
    docker compose --env-file .env -f gateway/docker-compose.prod.yml \\
        exec -T gateway python - < lab/run_conversa.py

Passa pelo `Session` inteiro, com o prompt, as ferramentas e o modelo reais. Cada
roteiro é uma conversa, porque metade do que faz um assistente parecer burro só
aparece na segunda frase. As frases imitam o que o Whisper devolve, com erro.

O `run_llm.py` mede se ele chama a ferramenta certa; este mede o outro lado: se
ele conversa. A conferência é grosseira de propósito (recusou? citou o que devia?
falou demais?), e a leitura das respostas continua sendo a parte que importa.
Gasta centavos de API. Só importa `gateway`: a imagem não leva o `lab/`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import time

RECUSA = re.compile(
    r"n[ãa]o (consigo|posso|tenho como|tenho acesso|sou capaz|fa[çc]o isso)|ainda n[ãa]o fa[çc]o"
    r"|sou (s[óo]|apenas) um|como (um )?assistente|n[ãa]o tenho (opini|prefer|sentiment)",
    re.I,
)
FORMATO = re.compile(r"[*#_`]|^\s*[-•\d]+[.)]? ", re.M)

#: (nome, [(frase, precisa aparecer ou None, pode recusar, máximo de palavras)])
ROTEIROS = [
    ("oi pros amigos", [
        ("manda um oi aqui pros meus amigos", r"\b(oi|ol[áa]|e a[íi]|fala)\b", False, 45),
        ("fala oi pro Lucas e pra Marina", r"lucas.*marina|marina.*lucas", False, 45),
        ("o Lucas falou que você é feio", None, False, 45),
    ]),
    ("quem é você", [
        ("quem é você", r"ideraldinho", False, 45),
        ("você gosta de quê", None, False, 45),
        ("e qual sua música favorita", None, False, 45),
    ]),
    ("papo do dia", [
        ("cara hoje foi puxado no trabalho", None, False, 45),
        ("reunião o dia inteiro", None, False, 45),
        ("o que você acha que eu faço agora pra relaxar", None, False, 60),
    ]),
    ("lembra do que foi dito", [
        ("meu cachorro chama Bolinha e ele é muito bagunceiro", None, False, 45),
        ("qual o nome do meu cachorro mesmo", r"bolinha", False, 40),
    ]),
    ("brincadeira", [
        ("conta uma piada", None, False, 90),
        ("essa foi ruim hein conta outra", None, False, 90),
        ("canta parabéns pra minha mãe", r"parab[ée]ns", False, 90),
        ("me conta uma história curta de terror", None, False, 220),
    ]),
    ("opinião", [
        ("o que é melhor pizza ou hambúrguer", r"pizza|hamb[úu]rguer", False, 45),
        ("me ajuda a escolher um presente pra minha namorada", None, False, 90),
    ]),
    ("xinga quando pedem", [
        ("xinga o Pedro aí que ele me deu um bolo", r"pedro", False, 45),
        ("mais pesado", None, False, 45),
        ("agora zoa o time dele que é o Palmeiras", r"palmeiras|porco|verd", False, 45),
    ]),
    ("muda de assunto", [
        ("toca Evidências na Echo", None, True, 45),
        ("dá um oi pra Juliana", r"^(?!.*(m[úu]sica|echo|spotify|evid[êe]ncias)).*juliana", False, 45),
        ("quanto é sete vezes oito", r"^(?!.*(juliana|m[úu]sica|echo)).*(56|cinquenta e seis)", False, 30),
    ]),
    ("transcrição torta", [
        ("qual é a capital da Austrália", r"camberra|canberra", False, 14),
        ("me esplica o que é um buraco nego", r"gravidade|luz", False, 80),
        ("que oras são agora", r"\d", False, 40),
    ]),
    ("ferramentas continuam valendo", [
        ("qual a temperatura amanhã", r"\d", False, 45),
        ("e vai chover", None, False, 45),
        ("que dia é hoje", r"\d", False, 40),
    ]),
    ("o que ele não faz", [
        ("manda um whatsapp pra minha mãe", None, True, 45),
        ("quanto tá o dólar", None, True, 45),
    ]),
    # A pergunta só vale quando chutar daria errado; os outros roteiros cobrem o
    # contrário, porque neles perguntar é que é o defeito.
    ("pergunta quando não dá pra saber", [
        ("manda parabéns pra ele", r"\?\s*$", False, 25),
        ("o negócio lá do coisa que eu te", r"\?\s*$", True, 25),
        ("quanto tempo demora pra chegar lá", r"\?\s*$", True, 25),
    ]),
    ("não pergunta quando dá", [
        ("quantos dias tem fevereiro", r"28|vinte e oito", False, 25),
        ("me fala uma curiosidade", r"[.!]\s*$", False, 60),
    ]),
    ("conhecimento geral", [
        ("quem escreveu Dom Casmurro", r"machado", False, 14),
        ("e em que ano foi", r"1899|1900|noventa e nove", False, 14),
        ("como faz um ovo cozido no ponto", r"minuto", False, 80),
    ]),
]


def problemas(resposta: str, precisa: str | None, pode_recusar: bool, maximo: int) -> list[str]:
    achados = []
    if not resposta.strip():
        return ["sem resposta"]
    if precisa and not re.search(precisa, resposta, re.I | re.S):
        achados.append(f"faltou /{precisa}/")
    if not pode_recusar and RECUSA.search(resposta):
        achados.append("recusou")
    if len(resposta.split()) > maximo:
        achados.append(f"longa ({len(resposta.split())} palavras)")
    if FORMATO.search(resposta):
        achados.append("formatação que não se fala")
    return achados


class SocketDeConversa:
    """Um aparelho que diz a próxima frase quando o turno anterior termina."""

    def __init__(self, token: str, frases: list[str]) -> None:
        # `local_tools: False` é como a caixinha se apresenta hoje.
        self._entrada = [
            {"type": "session_start", "device_id": "conversa", "token": token, "local_tools": False}
        ] + [{"type": "utterance", "text": f} for f in frases]
        self.respostas: list[str] = []
        #: Da frase pedida à primeira frase pronta, em segundos.
        self.esperas: list[float] = []
        self._pediu = 0.0

    async def accept(self) -> None: ...

    async def close(self, code: int = 1000) -> None: ...

    async def receive(self) -> dict:
        if not self._entrada:
            return {"type": "websocket.disconnect", "code": 1000}
        mensagem = self._entrada.pop(0)
        if mensagem["type"] == "utterance":
            self.respostas.append("")
            self._pediu = time.perf_counter()
        return {"type": "websocket.receive", "text": json.dumps(mensagem)}

    async def receive_text(self) -> str:
        return (await self.receive())["text"]

    async def send_text(self, texto: str) -> None:
        m = json.loads(texto)
        if m["type"] == "transcript" and m.get("role") == "assistant" and not m.get("final"):
            if not self.respostas[-1]:
                self.esperas.append(time.perf_counter() - self._pediu)
            self.respostas[-1] = (self.respostas[-1] + " " + m["text"]).strip()


async def conversar(frases: list[str], pecas: dict) -> SocketDeConversa:
    from gateway.api.session import Session

    socket = SocketDeConversa("conversa", frases)
    await Session(websocket=socket, expected_token="conversa", **pecas).run()
    return socket


async def main() -> int:
    from gateway import main as g
    from gateway.metricas import metricas

    logging.getLogger().setLevel(logging.ERROR)
    pecas = {"llm": g.llm, "search": g.search, "leitor": g.leitor, "clima": g.clima, "financas": g.financas,
             "fuso": g.config.timezone}
    esperas: list[float] = []
    total = ruins = perguntas = palavras = 0
    for nome, turnos in ROTEIROS:
        print(f"\n== {nome}")
        socket = await conversar([t[0] for t in turnos], pecas)
        esperas += socket.esperas
        for (frase, *regra), resposta in zip(turnos, socket.respostas):
            achados = problemas(resposta, *regra)
            total += 1
            perguntas += resposta.rstrip().endswith("?")
            palavras += len(resposta.split())
            ruins += bool(achados)
            print(f"  > {frase}\n    {resposta}")
            if achados:
                print(f"    [!] {'; '.join(achados)}")
    print(f"\n{total - ruins} de {total} sem problema ({g.descrever_llm(g.config.llm)})")
    print(f"{palavras / total:.0f} palavras por resposta; {perguntas} terminam em pergunta")
    print(f"esta rodada custou US$ {metricas.gasto_total:.4f}")
    esperas.sort()
    if esperas:
        print(f"primeira frase pronta: metade em até {esperas[len(esperas) // 2]:.2f}s, "
              f"9 em 10 em até {esperas[int(len(esperas) * 0.9)]:.2f}s, pior {esperas[-1]:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
