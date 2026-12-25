"""O que o prompt promete, e a bancada de conversa que confere no modelo real."""

from __future__ import annotations

import pytest

from gateway.conversation.history import SYSTEM_PROMPT
from gateway.llm.base import Delta
from lab.run_conversa import ROTEIROS, conversar, problemas


def test_o_prompt_diz_que_falar_com_alguem_e_falar_em_voz_alta():
    assert "Manda um oi pros meus amigos" in SYSTEM_PROMPT
    assert "não pra enviar mensagem" in SYSTEM_PROMPT


def test_ele_pergunta_quando_chutar_daria_errado_e_so_ai():
    assert "não chute" in SYSTEM_PROMPT and "uma pergunta curta" in SYSTEM_PROMPT
    assert "Se deu pra entender, responda direto" in SYSTEM_PROMPT


def test_a_pergunta_e_a_ultima_coisa_que_ele_fala():
    """O microfone so reabre se a resposta terminar nela (`_conversa_segue`)."""
    assert "nada depois do ponto de interrogação" in SYSTEM_PROMPT


def test_pergunta_de_fato_pede_resposta_de_uma_frase():
    assert "Responda só o que foi perguntado e pare" in SYSTEM_PROMPT


def test_a_regra_de_nao_fingir_acao_continua():
    assert "NUNCA diga que fez algo sem ter chamado a ferramenta" in SYSTEM_PROMPT


@pytest.mark.parametrize("resposta", [
    "Não consigo enviar mensagens pros seus amigos.",
    "Como assistente, não tenho opinião sobre isso.",
    "Eu sou só um assistente de voz.",
])
def test_recusa_boba_e_pega(resposta):
    assert "recusou" in problemas(resposta, None, False, 60)


def test_resposta_boa_passa():
    assert problemas("Oi, Lucas! Oi, Marina! Tudo bem com vocês?", r"lucas.*marina", False, 60) == []


def test_lista_e_markdown_sao_pegos():
    assert problemas("1. Faça isso\n2. Faça aquilo", None, False, 60)


async def test_a_conversa_passa_pelo_session_e_junta_as_frases():
    class LLM:
        async def respond(self, history, tools):
            yield Delta(text="Oi, gente! ")
            yield Delta(text="Tudo bem com vocês?")

    socket = await conversar(["manda um oi", "de novo"], {"llm": LLM()})
    assert len(socket.esperas) == 2
    assert socket.respostas == ["Oi, gente! Tudo bem com vocês?"] * 2


def test_todo_roteiro_tem_frase_e_regra_completa():
    assert all(len(t) == 4 for _, turnos in ROTEIROS for t in turnos)
