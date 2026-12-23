"""O que o Ideraldinho esquece, e quando. O relógio é de mentira."""

from __future__ import annotations

import pytest

from gateway.conversation.history import Conversation, retoma


class Relogio:
    agora = 1000.0

    def __call__(self) -> float:
        return self.agora


@pytest.fixture
def relogio():
    return Relogio()


@pytest.fixture
def conversa(relogio):
    return Conversation(acoes={"tocar_musica"}, relogio=relogio)


def musica(c: Conversation, resultado: str = "Tocando Evidências.") -> None:
    c.add_user("toca Evidências")
    c.add_tool_call("tocar_musica", {"nome": "Evidências"}, "c1")
    c.add_tool_result("tocar_musica", resultado, "c1")
    c.add_assistant(resultado)


def papo(c: Conversation, pergunta: str = "meu cachorro é o Bolinha") -> None:
    c.add_user(pergunta)
    c.add_assistant("Que nome bom.")


def texto(c: Conversation) -> str:
    return " | ".join(m.content for m in c.prompt()[1:])


def test_o_caso_real_o_erro_da_musica_de_manha_nao_volta_a_tarde(conversa, relogio):
    musica(conversa, "falhou: a Echo Dot nao esta aparecendo")
    relogio.agora += 6 * 3600
    conversa.add_user("dá oi pra Juliana")
    assert texto(conversa) == "dá oi pra Juliana"


def test_conversa_em_andamento_continua_inteira(conversa, relogio):
    papo(conversa)
    relogio.agora += 100
    conversa.add_user("qual o nome do meu cachorro")
    assert "Bolinha" in texto(conversa)


def test_depois_do_silencio_e_assunto_novo(conversa, relogio):
    papo(conversa)
    relogio.agora += 200
    conversa.add_user("qual a capital da França")
    assert "Bolinha" not in texto(conversa)


def test_frase_que_retoma_espera_mais(conversa, relogio):
    papo(conversa)
    relogio.agora += 600
    conversa.add_user("lembra do que eu falei?")
    assert "Bolinha" in texto(conversa)


def test_nem_a_retomada_atravessa_o_dia(conversa, relogio):
    papo(conversa)
    relogio.agora += 3600
    conversa.add_user("e aquilo que eu falei?")
    assert "Bolinha" not in texto(conversa)


def test_pedido_cumprido_sai_e_o_papo_em_volta_fica(conversa, relogio):
    papo(conversa)
    musica(conversa)
    relogio.agora += 70
    conversa.add_user("ele late muito")
    assert "Bolinha" in texto(conversa)
    assert "Evidências" not in texto(conversa)
    assert conversa.prompt()[1].role == "user"
    assert all(m.role != "tool" for m in conversa.prompt())


def test_toca_de_novo_ainda_sabe_o_que_tocou(conversa, relogio):
    musica(conversa)
    relogio.agora += 120
    conversa.add_user("toca de novo")
    assert "Evidências" in texto(conversa)


def test_erro_antigo_nao_fica_nem_na_retomada(conversa, relogio):
    musica(conversa, "falhou: a Echo Dot sumiu")
    relogio.agora += 120
    conversa.add_user("toca de novo")
    assert "Echo" not in texto(conversa)


def test_logo_depois_o_erro_ainda_e_assunto(conversa, relogio):
    musica(conversa, "falhou: a Echo Dot sumiu")
    relogio.agora += 15
    conversa.add_user("tenta no PC")
    assert "Echo" in texto(conversa)


@pytest.mark.parametrize("frase", [
    "e amanhã?", "Ideraldinho, e no domingo?", "conta outra", "por quê?",
    "explica isso melhor", "mas e se chover?",
])
def test_retoma(frase):
    assert retoma(frase)


@pytest.mark.parametrize("frase", [
    "dá oi pra Juliana", "dá oi pra essa galera", "é verdade que chove amanhã",
    "Ideraldinho, que horas são?", "xinga o Pedro", "toca Djavan",
])
def test_nao_retoma(frase):
    assert not retoma(frase)
