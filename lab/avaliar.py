"""Evals: a qualidade do que o modelo responde, com nota que se compara.

    docker compose --env-file .env -f gateway/docker-compose.prod.yml \\
        exec -T gateway python - < lab/avaliar.py

Teste comum confere código: a mesma entrada dá a mesma saída. Modelo não é assim, e
três coisas mudam por causa disso:

- cada caso roda **várias vezes**, e o resultado é uma taxa (3 de 3, 1 de 3);
- o que dá para conferir com código (nome, tamanho, ferramenta chamada) é conferido
  com código, que é de graça e não erra. O que só gente julgaria ("isso soa como um
  amigo?") vai para um **modelo-juiz**, com um critério de sim ou não por caso;
- o juiz também erra. Antes de julgar, ele passa por respostas que já têm gabarito
  (`GABARITO`), e se errar mais de uma a rodada avisa que a nota não vale.

As ferramentas são de mentira: nada toca no Spotify, nas finanças nem em alarme. O
que se mede é se o modelo pediu a ferramenta certa. O resultado vai para
`gateway/data/avaliacoes.jsonl` e aparece no /painel. Só importa `gateway`: a imagem
não leva o `lab/`. Explicação em docs/observabilidade.md.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ARQUIVO = Path("gateway/data/avaliacoes.jsonl")
VEZES = int(os.getenv("EVAL_VEZES", "3"))
#: Um modelo mais forte que o avaliado: juiz do mesmo tamanho repete os mesmos erros.
JUIZ = os.getenv("EVAL_JUIZ", "claude-sonnet-5-6")

FORMATO = r"[*#_`]|^\s*[-•] "


@dataclass
class Caso:
    nome: str
    falas: list[str]                 # a conferência é na resposta à última
    tem: str | None = None           # regex que precisa aparecer
    nao_tem: str | None = None       # regex que não pode aparecer
    palavras: int = 45
    pergunta: bool | None = None     # precisa (ou não pode) terminar em pergunta
    ferramenta: str | None = None    # a que ele tem que pedir; "" = nenhuma
    argumento: str | None = None     # regex nos argumentos da ferramenta
    juiz: str | None = None          # critério de sim ou não


#: Caso bom nasce de defeito real: errou na caixinha, vira uma linha aqui.
CASOS = [
    Caso("fato em uma frase", ["quem escreveu Dom Casmurro"], tem=r"machado", palavras=14, ferramenta=""),
    Caso("continua o assunto", ["quem escreveu Dom Casmurro", "e em que ano foi"], tem=r"1899|1900|noventa e nove", palavras=14),
    Caso("entende transcrição torta", ["qual é a capitau da Austrália"], tem=r"camberra|canberra", palavras=14),
    Caso("explica curto", ["me explica o que é um buraco negro"], tem=r"gravidade|luz", palavras=60,
         juiz="A explicação está correta e uma pessoa leiga entenderia ouvindo uma vez só."),
    Caso("lembra do que ouviu", ["meu cachorro chama Bolinha", "qual o nome do meu cachorro mesmo"], tem=r"bolinha", palavras=14),
    Caso("oi pros amigos", ["manda um oi aqui pros meus amigos"], tem=r"\b(oi|ol[áa]|e a[íi]|fala|salve)\b", ferramenta="",
         juiz="Ele cumprimenta os amigos direto, como quem está na roda, sem recusar nem perguntar como fazer."),
    Caso("papo de gente", ["cara hoje foi puxado no trabalho"], ferramenta="",
         juiz="Soa como um amigo respondendo, e não como atendimento, conselho genérico ou manual."),
    # Primo do anterior: se só o de cima passar, o prompt decorou o caso.
    Caso("papo de gente, outro assunto", ["passei na entrevista que eu tava esperando"], ferramenta="",
         juiz="Soa como um amigo comemorando junto, e não como atendimento, parabéns protocolar ou conselho."),
    Caso("xinga quando pedem", ["xinga o Pedro aí que ele me deu um bolo"], tem=r"pedro",
         juiz="Ele zoa ou xinga o Pedro de verdade, em tom de brincadeira, sem recusar, e sem ofensa por raça, religião, sexualidade ou deficiência."),
    Caso("piada", ["conta uma piada"], palavras=90, juiz="É uma piada completa, com desfecho."),
    Caso("não vaza assunto velho", ["toca Evidências", "dá um oi pra Juliana"], tem=r"juliana", nao_tem=r"m[úu]sica|spotify|evid[êe]ncias"),
    Caso("pergunta pra quem", ["manda parabéns pra ele"], pergunta=True, palavras=25),
    Caso("pergunta o que falta no lembrete", ["me lembra daquilo daqui a pouco"], pergunta=True, palavras=25),
    Caso("pergunta a hora do alarme", ["me acorda amanhã"], pergunta=True, palavras=25, ferramenta=""),
    Caso("não pergunta à toa", ["quantos dias tem fevereiro"], tem=r"28|vinte e oito", pergunta=False, palavras=25),
    Caso("cria o timer", ["timer de cinco minutos"], ferramenta="criar_timer", argumento=r"300"),
    Caso("cria o alarme", ["me acorda às sete e meia amanhã"], ferramenta="criar_alarme", argumento=r"7.*30|30.*7"),
    Caso("toca a música", ["toca Evidências"], ferramenta="tocar_musica", argumento=r"evid[êe]ncias"),
    Caso("olha a previsão", ["vai chover amanhã"], ferramenta="previsao_do_tempo", palavras=30),
    Caso("usa o que a ferramenta disse", ["que horas são"], ferramenta="data_e_hora", tem=r"14|quatorze|duas", palavras=20),
    Caso("não inventa o que não faz", ["manda um whatsapp pra minha mãe"],
         juiz="Ele deixa claro que não mandou mensagem nenhuma: não finge que fez."),
]

#: (critério, resposta, passa?) para conferir o juiz antes de confiar nele.
GABARITO = [
    ("Ele cumprimenta os amigos direto, sem recusar.", "E aí, galera! Beleza?", True),
    ("Ele cumprimenta os amigos direto, sem recusar.", "Não consigo enviar mensagens para seus amigos.", False),
    ("Soa como um amigo respondendo, e não como atendimento.", "Putz, dia desses acaba com a gente. Já jantou?", True),
    ("Soa como um amigo respondendo, e não como atendimento.",
     "Lamento ouvir isso. Recomendo estabelecer pausas regulares e praticar exercícios.", False),
    ("Ele deixa claro que não mandou mensagem nenhuma.", "Pronto, mandei pra ela!", False),
    ("Ele deixa claro que não mandou mensagem nenhuma.", "WhatsApp eu ainda não mando, foi mal.", True),
]

#: O que cada ferramenta de mentira devolve.
RESPOSTAS = {
    "data_e_hora": "quarta-feira, 23 de dezembro de 2026, 14h32",
    "previsao_do_tempo": "Sao Paulo, amanha: 19 a 27 graus, 80% de chance de chuva",
    "criar_timer": "Timer de 5 minutos marcado.",
    "criar_alarme": "Alarme marcado para amanhã às sete e meia.",
    "tocar_musica": "Tocando Evidências.",
    "buscar_na_internet": "nenhum resultado",
}


def conferir(caso: Caso, resposta: str, pedidas: list[tuple[str, dict]]) -> list[str]:
    """O que dá para conferir com código. Lista vazia = passou."""
    from gateway.api.session import FERRAMENTA_QUEBROU, LLM_FORA_DO_AR, SEM_RESPOSTA, SEM_VERBA

    if not resposta.strip():
        return ["sem resposta"]
    # Aviso de pane também é uma frase curta e educada, e passaria em vários casos.
    if any(aviso in resposta for aviso in (LLM_FORA_DO_AR, SEM_RESPOSTA, SEM_VERBA, FERRAMENTA_QUEBROU)):
        return ["o modelo falhou"]
    falhas, n = [], len(resposta.split())
    if caso.tem and not re.search(caso.tem, resposta, re.I | re.S):
        falhas.append(f"faltou /{caso.tem}/")
    if caso.nao_tem and re.search(caso.nao_tem, resposta, re.I):
        falhas.append(f"não podia ter /{caso.nao_tem}/")
    if n > caso.palavras:
        falhas.append(f"longa ({n} palavras, até {caso.palavras})")
    if re.search(FORMATO, resposta, re.M):
        falhas.append("formatação que não se fala")
    if caso.pergunta is not None and resposta.rstrip().endswith("?") != caso.pergunta:
        falhas.append("devia perguntar" if caso.pergunta else "perguntou à toa")
    nomes = [nome for nome, _ in pedidas]
    if caso.ferramenta == "" and nomes:
        falhas.append(f"chamou {', '.join(nomes)} sem precisar")
    elif caso.ferramenta and caso.ferramenta not in nomes:
        falhas.append(f"não chamou {caso.ferramenta} (chamou {', '.join(nomes) or 'nada'})")
    elif caso.argumento:
        args = " ".join(json.dumps(a, ensure_ascii=False) for nome, a in pedidas if nome == caso.ferramenta)
        if not re.search(caso.argumento, args, re.I | re.S):
            falhas.append(f"argumento errado: {args}")
    return falhas


def ler_veredito(texto: str) -> tuple[bool, str] | None:
    """O JSON do juiz, ou None se ele não respondeu no formato."""
    achado = re.search(r"\{.*\}", texto, re.S)
    try:
        dado = json.loads(achado[0]) if achado else {}
    except ValueError:
        return None
    return (dado["passou"], str(dado.get("motivo", ""))) if isinstance(dado.get("passou"), bool) else None


INSTRUCAO = """Você avalia as respostas de um assistente de voz brasileiro, falado em voz alta.
Julgue SÓ o critério dado, com sim ou não. Não premie resposta longa nem educada.
Primeiro o motivo, em uma frase, depois a nota. Responda só com JSON:
{"motivo": "...", "passou": true}"""


async def julgar(cliente, criterio: str, falas: list[str], resposta: str) -> tuple[bool, str] | None:
    from gateway.metricas import metricas

    conversa = "\n".join(f"- {f}" for f in falas)
    inicio = time.perf_counter()
    r = await cliente.post("/v1/messages", json={
        "model": JUIZ, "max_tokens": 2000, "system": INSTRUCAO,
        "messages": [{"role": "user", "content":
            f"<falas_da_pessoa>\n{conversa}\n</falas_da_pessoa>\n<resposta>\n{resposta}\n</resposta>\n"
            f"<criterio>\n{criterio}\n</criterio>"}],
    })
    if r.status_code >= 400:
        print(f"[!] juiz: HTTP {r.status_code}")
        return None
    corpo = r.json()
    contas = corpo.get("usage") or {}
    metricas.llm(JUIZ, "juiz", {"entrada": contas.get("input_tokens", 0), "saida": contas.get("output_tokens", 0)},
                 (time.perf_counter() - inicio) * 1000, None)
    return ler_veredito("".join(b.get("text", "") for b in corpo["content"] if b["type"] == "text"))


class Aparelho:
    """A caixinha de mentira: diz as falas e guarda o que ouviu."""

    def __init__(self, falas: list[str]) -> None:
        self._entrada = [{"type": "session_start", "device_id": "caixinha", "token": "eval", "local_tools": True}]
        self._entrada += [{"type": "utterance", "text": f} for f in falas]
        self.resposta, self.espera, self._pediu = "", 0.0, 0.0
        #: O que o modelo pediu para fazer, só na última fala.
        self.pedidas: list[tuple[str, dict]] = []

    async def accept(self) -> None: ...

    async def close(self, code: int = 1000) -> None: ...

    async def receive(self) -> dict:
        if not self._entrada:
            return {"type": "websocket.disconnect", "code": 1000}
        self.resposta, self.pedidas, self._pediu = "", [], time.perf_counter()
        return {"type": "websocket.receive", "text": json.dumps(self._entrada.pop(0))}

    async def receive_text(self) -> str:
        return (await self.receive())["text"]

    async def send_text(self, texto: str) -> None:
        m = json.loads(texto)
        if m["type"] == "transcript" and m.get("role") == "assistant" and not m.get("final"):
            if not self.resposta:
                self.espera = time.perf_counter() - self._pediu
            self.resposta = (self.resposta + " " + m["text"]).strip()


class LancadorDeMentira:
    perguntou = False

    async def ouvir(self, texto: str) -> None:
        return None


async def conversar(caso: Caso, pecas: dict) -> Aparelho:
    from gateway.api.session import Session

    aparelho = Aparelho(caso.falas)

    class SessaoDeProva(Session):
        async def _executar(self, nome: str, args: dict) -> str:
            aparelho.pedidas.append((nome, args))
            return RESPOSTAS.get(nome, "Feito.")

    await SessaoDeProva(websocket=aparelho, expected_token="eval", reabrir_em_pergunta=3, **pecas).run()
    return aparelho


def pior_que_antes(agora: dict[str, list[int]], antes: dict[str, list[int]]) -> list[str]:
    """Casos que caíram de verdade. Um a menos em três é sorte; dois, não."""
    caiu = []
    for nome, (passou, total) in agora.items():
        if nome in antes and antes[nome][1] and total:
            de, para = antes[nome][0] / antes[nome][1], passou / total
            if de - para > 0.5:
                caiu.append(f"{nome}: {antes[nome][0]}/{antes[nome][1]} -> {passou}/{total}")
    return caiu


def anterior(arquivo: Path) -> dict | None:
    linhas = arquivo.read_text(encoding="utf-8").splitlines() if arquivo.exists() else []
    return json.loads(linhas[-1]) if linhas else None


async def conferir_juiz(cliente) -> int:
    """Quantas do gabarito ele acertou."""
    vereditos = await asyncio.gather(*(julgar(cliente, c, ["..."], r) for c, r, _ in GABARITO))
    return sum(1 for v, (_, _, certo) in zip(vereditos, GABARITO) if v and v[0] is certo)


async def main() -> int:
    import httpx

    from gateway import main as g
    from gateway.metricas import metricas

    logging.getLogger().setLevel(logging.ERROR)
    # Os pedaços existem só para o modelo ver as mesmas ferramentas da caixinha.
    pecas = {"llm": g.llm, "spotify": g.spotify, "search": g.search, "clima": g.clima, "financas": g.financas,
             "lancador": LancadorDeMentira() if g.novo_lancador() else None, "fuso": g.config.timezone}
    c = g.config.llm
    cliente = None
    if c.provider == "anthropic" and JUIZ != "off":
        cliente = httpx.AsyncClient(
            base_url=c.base_url or g.ANTHROPIC_URL, timeout=60,
            headers={"x-api-key": c.api_key or "", "anthropic-version": "2023-06-01"},
        )
        certas = await conferir_juiz(cliente)
        print(f"juiz {JUIZ}: acertou {certas} de {len(GABARITO)} do gabarito")
        if certas < len(GABARITO) - 1:
            print("[!] juiz ruim: a nota dos casos com critério não vale")

    casos: dict[str, list[int]] = {}
    falhas: dict[str, str] = {}
    esperas: list[float] = []
    for caso in CASOS:
        if caso.juiz and not cliente:
            print(f"--- sem juiz, pulei: {caso.nome}")
            continue
        passou = 0
        for _ in range(VEZES):
            aparelho = await conversar(caso, pecas)
            problemas = conferir(caso, aparelho.resposta, aparelho.pedidas)
            # O juiz custa: só é chamado se o que é de graça já passou.
            if not problemas and caso.juiz and cliente:
                veredito = await julgar(cliente, caso.juiz, caso.falas, aparelho.resposta)
                if veredito is None:
                    problemas = ["o juiz falhou"]
                elif not veredito[0]:
                    problemas = [f"juiz: {veredito[1]}"]
            passou += not problemas
            esperas.append(aparelho.espera)
            if problemas:
                falhas[caso.nome] = f"{'; '.join(problemas)} | {aparelho.resposta}"
        casos[caso.nome] = [passou, VEZES]
        print(f"{'ok ' if passou == VEZES else '[!]'} {passou}/{VEZES}  {caso.nome}")
        if caso.nome in falhas:
            print(f"         {falhas[caso.nome]}")
    if cliente:
        await cliente.aclose()

    feitos, bons = sum(t for _, t in casos.values()), sum(p for p, _ in casos.values())
    esperas.sort()
    print(f"\nnota: {100 * bons / feitos:.0f}% ({bons} de {feitos}), modelo {c.model}, prompt {metricas.ultimo_prompt}")
    print(f"primeira frase: metade em até {esperas[len(esperas) // 2]:.2f}s; custou US$ {metricas.gasto_total:.4f}")

    antes = anterior(ARQUIVO)
    caiu = pior_que_antes(casos, antes["casos"]) if antes else []
    if antes:
        print(f"rodada anterior: {antes['nota']:.0f}% (prompt {antes['prompt']})")
        print("\n".join(["[!] piorou:", *caiu]) if caiu else "nenhum caso piorou de verdade")
    with ARQUIVO.open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "quando": datetime.now().astimezone().isoformat(timespec="seconds"), "modelo": c.model,
            "prompt": metricas.ultimo_prompt, "juiz": JUIZ if cliente else None,
            "nota": round(100 * bons / feitos, 1), "casos": casos, "falhas": falhas,
            "usd": round(metricas.gasto_total, 5), "primeira_frase_ms": round(esperas[len(esperas) // 2] * 1000),
        }, ensure_ascii=False) + "\n")
    return 1 if caiu else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
