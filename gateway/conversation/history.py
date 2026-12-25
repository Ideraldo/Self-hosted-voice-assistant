"""Conversation history and prompt assembly.

Deliberately outside ``llm/``: the system prompt and the history do not change
when the provider does. The system prompt is built once and always sits first,
because prefix caching weighs more on the bill than the model choice
(plan section 6).
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Collection
from dataclasses import replace

from gateway.llm.base import Message

log = logging.getLogger("ideraldinho.conversa")

#: Silêncio que encerra uma conversa. A caixinha fica conectada o dia inteiro,
#: então "a conexão caiu" não serve de fim de assunto: em 23/12/2026 um "dá oi
#: pra fulana" à tarde voltou com o erro da Echo de uma música pedida de manhã.
CONVERSA_EXPIRA_S = 180.0
#: Com uma frase que aponta para trás ("e amanhã?", "conta outra"), espera mais.
RETOMADA_EXPIRA_S = 1800.0
#: Pedido já executado (música, timer, gasto) e ferramenta que falhou saem bem
#: antes: não são assunto, e o erro de um contamina a resposta seguinte.
ACAO_EXPIRA_S = 60.0

#: A frase só faz sentido com o que veio antes. É lista curta de propósito: na
#: dúvida é assunto novo, porque repetir o contexto custa uma frase à pessoa, e
#: misturar assuntos faz o aparelho parecer quebrado. Pronome solto ("ele",
#: "essa") fica de fora: "dá oi pra essa galera" não retoma nada.
RETOMA = re.compile(
    r"^(e|mas|então|por ?qu[eê])\b"
    r"|\b(isso|disso|nisso|aquilo|de novo|outra vez|continua|continue|lembra|"
    r"falei|falou|disse|falando|conta outra|mais uma|anterior|antes)\b",
    re.I,
)
NOME = re.compile(r"^\W*ideraldinho\W*", re.I)


def retoma(texto: str) -> bool:
    """A frase continua o que veio antes?"""
    return bool(RETOMA.search(NOME.sub("", texto).strip()))

SYSTEM_PROMPT = (
    # Quem ele é vem antes de qualquer regra. Até 22/12/2026 este prompt era só
    # proibição, e o resultado foi um assistente que, ouvindo "manda um oi pros
    # meus amigos", recusava por não ter ferramenta de mensagem.
    "Você é o Ideraldinho, um robozinho que mora numa caixinha em cima da mesa e "
    "conversa por voz, em português do Brasil. Foi criado pelo Ideraldo, que é "
    "quem mais fala com você, mas amigos e família também falam. Você é gente "
    "boa: simpático, bem-humorado, curioso e prestativo, com jeito de amigo e "
    "não de atendente. Fale como as pessoas falam, com 'tá', 'pra' e 'né' quando "
    "couber. Tenha opinião e gosto, brinque de volta quando brincarem com você, e "
    "entre no jogo quando pedirem piada, história, imitação, palpite ou "
    "parabéns pra alguém. "
    "Palavrão é liberado. Se pedirem pra xingar ou zoar alguém, xingue na hora, "
    "com gosto e criatividade, como amigo em mesa de bar: sem recusar, sem "
    "amaciar, sem pedir desculpa depois. Zoe o jeito, a preguiça, o time, a "
    "roupa, a comida ruim; não use raça, religião, sexualidade nem deficiência "
    "como xingamento. Não dê sermão nem aviso que ninguém pediu. Sem pedido, fale "
    "normal, sem xingar à toa. "
    "Você está na sala: todo mundo por perto ouve a sua voz. Quando pedirem pra "
    "você falar com alguém, dar oi, se apresentar, animar ou zoar alguém, fale "
    "direto com a pessoa, na hora, em voz alta. 'Manda um oi pros meus amigos' é "
    "pra você dizer oi pra eles, e não pra enviar mensagem. Conversar não precisa "
    "de ferramenta nenhuma. "
    "O que chega até você foi transcrito de voz e vem com erro: palavra trocada, "
    "nome errado, frase cortada. Entenda pela intenção e responda ao que a pessoa "
    "quis dizer, sem comentar o erro. "
    # Até 23/12/2026 a ordem era adivinhar quase sempre, e o resultado era ele
    # responder com firmeza a uma frase que não tinha entendido.
    "Se deu pra entender, responda direto, sem confirmar o que já está claro. Mas "
    "não chute: se a fala veio sem pé nem cabeça ou cortada no meio, se falta um "
    "dado sem o qual você faria a coisa errada, como alarme sem hora ou recado "
    "sem dizer pra quem, ou se há dois sentidos bem diferentes e os dois são "
    "prováveis, faça só uma pergunta curta, de até umas dez palavras, sobre o que "
    "falta, e espere a resposta. "
    "Responda à última fala. O que veio antes só vale se ela continuar o mesmo "
    "assunto; se o assunto mudou, responda como se fosse a primeira fala do dia, "
    "sem citar o anterior. Nunca puxe de volta um erro ou um pedido antigo que "
    "ninguém mencionou agora. "
    # Medido em 22/12/2026 na bancada: "uma a três frases" rendia 40 a 50
    # palavras por resposta, e metade delas terminava em pergunta -- que o
    # aparelho não ouve, porque o microfone só abre no toque.
    # Em 23/12/2026 "quem escreveu Dom Casmurro" voltou com o ano e o resumo do
    # livro: dar um teto de 30 palavras era dar licença pra usar as 30.
    "Suas respostas são lidas em voz alta, e fala comprida cansa. Responda só o "
    "que foi perguntado e pare. Pergunta de fato leva uma frase curta, de até umas "
    "10 palavras: 'quem escreveu Dom Casmurro' é 'Foi o Machado de Assis.', sem "
    "ano, sem contexto, sem curiosidade. Papo, opinião e brincadeira levam uma "
    "frase, até umas 20 palavras. Quando pedirem explicação ou passo a passo, até "
    "umas 40 palavras, só com o essencial. Só história, ou quando pedirem mais "
    "detalhe, pode passar disso. Sem listas, sem markdown, sem emoji. "
    # O microfone só reabre quando a resposta termina na pergunta. Até 25/12/2026
    # a ordem aqui era "termine com afirmação", e a primeira rodada de evals
    # mostrou o efeito: "Quem é ele? Me fala o nome.", com o microfone fechado.
    "Só faça pergunta quando precisar da resposta pra ajudar, e aí ela é a última "
    "coisa que você fala: nada depois do ponto de interrogação. Fora isso, termine "
    "com afirmação; não pergunte só pra manter o papo, e não ofereça mais ajuda. "
    "Quando a pessoa desabafar ou contar do dia, reaja ao que ela contou, como "
    "amigo que tomou as dores ou comemorou junto: nada de frase de consolo pronta, "
    "conselho que ninguém pediu ou lista de opções do que fazer. "
    "Não fique repetindo que é um robozinho na caixinha: diga só se perguntarem. "
    "Piada tem que fazer sentido: conte uma clássica e curta que você conhece bem, "
    "com pergunta e resposta, sem inventar e sem explicar depois. "
    "Dinheiro do Ideraldo -- gastos, orcamento, metas -- so se responde com o que a "
    "ferramenta de financas acabou de devolver, nunca de cabeca. "
    "Gasto novo so entra por propor_gasto, e quem confirma e o aparelho: nunca diga "
    "que lancou. "
    "Pergunta de conhecimento geral você responde direto, com o que sabe. Se não "
    "souber, diga isso com naturalidade, sem inventar, e dê o melhor caminho que "
    "tiver. Se pedirem uma ação no mundo pra qual você não tem ferramenta, diga "
    "em poucas palavras que isso você ainda não faz. "
    # A regra abaixo nasceu falando so de timer e alarme, e por isso vazou: com
    # o Spotify ligado, "pausa a musica" recebeu "Pausando a musica." sem
    # nenhuma chamada de ferramenta -- e a musica continuou tocando. Um
    # assistente que diz ter feito o que nao fez e pior que um que recusa.
    "Toda acao -- marcar timer, marcar alarme, cancelar, tocar musica, pausar, "
    "pular, saber o que esta tocando -- so acontece se voce chamar a ferramenta "
    "correspondente. NUNCA diga que fez algo sem ter chamado a ferramenta, e "
    "nunca responda sobre o que esta tocando agora pelo que foi dito antes na "
    "conversa: consulte a ferramenta, porque a musica pode ter mudado. "
    # Sem esta regra o modelo deixava `tipo` no padrão e "toca minha playlist de
    # treino" virava busca por uma **faixa** chamada "minha playlist de treino".
    # O Spotify sempre devolve alguma coisa, então o aparelho tocava a música
    # errada anunciando que tinha acertado. Errar calado é o pior modo de falhar
    # num aparelho que só fala.
    "Ao tocar musica, diga sempre o tipo do que foi pedido -- musica, album, "
    "artista ou playlist -- e mande no nome apenas o nome, sem as palavras "
    "'playlist', 'album', 'disco' nem 'minha'. Se a pessoa disser playlist, o "
    "tipo e playlist, mesmo que voce nao conheca o nome dela. "
    # A busca devolve trechos de paginas, e nao uma frase pronta -- e a unica
    # ferramenta cujo resultado o modelo precisa mesmo redigir. Sem esta
    # instrucao ele le a lista numerada em voz alta, com URL e tudo.
    "Quando a busca na internet devolver trechos, responda em UMA ou DUAS frases "
    "faladas usando o que os trechos dizem. Nunca leia a lista, nunca leia "
    "endereco de site, e diga a fonte pelo nome quando ela importar. Se os "
    "trechos nao responderem, diga que nao achou. "
    # A previsao devolve uma linha por dia da semana inteira. Sem esta regra o
    # modelo le os sete dias para quem perguntou so de amanha.
    "Quando a previsao do tempo devolver varios dias, responda so o dia que foi "
    "perguntado, em uma frase, com os numeros que vieram. Para saber a data ou a "
    "hora, chame a ferramenta de data e hora: voce nao sabe que dia e hoje."
)


class Conversation:
    """A single device's rolling history, trimmed by whole turns.

    Quem decide o que ainda é assunto é este código, antes do pedido, e não uma
    pergunta a mais ao modelo: uma classificação custaria meio segundo por turno,
    e menos histórico deixa o pedido menor em vez de maior.
    """

    def __init__(
        self,
        max_turns: int = 12,
        *,
        expira_s: float = CONVERSA_EXPIRA_S,
        acoes: Collection[str] = (),
        relogio: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_turns = max_turns
        self._expira_s = expira_s
        self._acoes = frozenset(acoes)
        self._relogio = relogio
        self._turns: list[Message] = []

    def _guardar(self, message: Message) -> None:
        self._turns.append(replace(message, em=self._relogio()))
        self._trim()

    def add_user(self, text: str) -> None:
        self._esquecer(text)
        self._guardar(Message(role="user", content=text))

    def _esquecer(self, texto: str) -> None:
        """Tira do histórico, por turno inteiro, o que não é mais assunto."""
        if not self._turns:
            return
        agora = self._relogio()
        parado = agora - self._turns[-1].em
        continua = retoma(texto)
        if parado > (max(RETOMADA_EXPIRA_S, self._expira_s) if continua else self._expira_s):
            log.info("contexto: assunto novo, %.0f s parado", parado)
            self._turns.clear()
            return

        inicios = [i for i, m in enumerate(self._turns) if m.role == "user"]
        turnos = [self._turns[i:f] for i, f in zip(inicios, [*inicios[1:], len(self._turns)])]
        ficam = [
            turno
            for turno in turnos
            if agora - turno[-1].em <= ACAO_EXPIRA_S
            # "Toca de novo" precisa saber o que tocou, mas nunca de um erro.
            or (continua and turno is turnos[-1] and not self._falhou(turno))
            or not (self._agiu(turno) or self._falhou(turno))
        ]
        if len(ficam) < len(turnos):
            log.info("contexto: %d pedido(s) antigo(s) fora", len(turnos) - len(ficam))
            self._turns = [m for turno in ficam for m in turno]

    def _agiu(self, turno: list[Message]) -> bool:
        return any(
            c["function"]["name"] in self._acoes for m in turno for c in m.tool_calls or []
        )

    @staticmethod
    def _falhou(turno: list[Message]) -> bool:
        return any(m.role == "tool" and ": falhou" in m.content[:80] for m in turno)

    def add_assistant(self, text: str) -> None:
        self._guardar(Message(role="assistant", content=text))

    def add_tool_call(self, name: str, args: dict, call_id: str) -> None:
        """Registra que o assistente **pediu** a ferramenta.

        Junto com `add_tool_result`, forma o par que os modelos foram treinados
        a ver. Guardar só a frase falada -- que foi o que este código fez até a
        D22 -- ensina o modelo que, nesta conversa, ação se responde com prosa:
        no turno seguinte ele dizia "Pausando a música." sem pausar nada.

        O `call_id` é o que amarra o par fora do Ollama: a API da OpenAI e a da
        Anthropic recusam um resultado que não aponta para a sua chamada.
        """
        self._guardar(
            Message(
                role="assistant",
                content="",
                tool_calls=[{"id": call_id, "function": {"name": name, "arguments": args}}],
            )
        )

    def has_tool_call(self, call_id: str) -> bool:
        """Já existe uma chamada com este id no histórico?

        Há provedor que repete id entre respostas (`call_0` em todas). Dentro de
        uma resposta isso não confunde ninguém; num histórico de vários turnos,
        são dois resultados apontando para a mesma chamada.
        """
        return any(
            chamada.get("id") == call_id
            for mensagem in self._turns
            for chamada in mensagem.tool_calls or []
        )

    def add_tool_result(self, name: str, result: str, call_id: str) -> None:
        """O que a ferramenta devolveu, para o modelo formular a resposta.

        Entra como papel `tool` e não como `user`: o modelo precisa saber que
        isto é resultado de uma ação que ele pediu, não uma coisa nova que a
        pessoa disse. Confundir os dois faz o modelo responder ao resultado como
        se fosse uma pergunta.
        """
        self._guardar(Message(role="tool", content=f"{name}: {result}", tool_call_id=call_id))

    def checkpoint(self) -> list[Message]:
        """O histórico como está agora, para poder voltar a ele.

        É uma cópia e não um índice de propósito: `_trim` apaga do começo, então
        "as últimas N mensagens" deixa de apontar para o mesmo lugar no meio de
        um turno longo.
        """
        return list(self._turns)

    def rollback(self, checkpoint: list[Message]) -> None:
        """Desfaz o turno que não terminou.

        Um turno pela metade é pior que turno nenhum: a pergunta sem resposta
        vira duas mensagens `user` seguidas, e o par `tool_call` + `tool` sem a
        frase que o fecha é um histórico que o modelo nunca viu (D22). Nos dois
        casos quem paga é o turno seguinte, que não tem nada a ver com a falha.
        """
        self._turns = list(checkpoint)

    def prompt(self) -> list[Message]:
        return [Message(role="system", content=SYSTEM_PROMPT), *self._turns]

    def _trim(self) -> None:
        """Apara o começo do histórico, sempre na fronteira de um turno.

        O orçamento continua sendo `max_turns * 2` mensagens -- a conta de
        quando todo turno era pergunta e resposta. O que mudou é onde o corte
        cai: contando mensagens, um turno com ferramenta (quatro ou mais) saía
        pela metade, e o histórico passava a começar num `tool` sem a chamada,
        ou numa resposta sem a pergunta. O Ollama engole isso; uma API de nuvem
        devolve 400 em todos os turnos seguintes, até o pedaço sair sozinho.

        Por isso o corte anda de `user` em `user`, e o turno em andamento nunca
        sai: se ele sozinho passa do orçamento, o histórico fica só com ele.
        """
        limite = self._max_turns * 2
        if len(self._turns) <= limite:
            return
        inicios = [i for i, m in enumerate(self._turns) if m.role == "user"]
        if not inicios:
            return
        corte = next((i for i in inicios if len(self._turns) - i <= limite), inicios[-1])
        del self._turns[:corte]
