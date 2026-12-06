"""O gateway exposto nao sobe com o token de exemplo.

Na VPS o token e a unica coisa entre a internet e as ferramentas. O compose de
producao liga a exigencia; estes testes garantem que ela recusa o que deve e
que, desligada, o PC continua subindo com o token de desenvolvimento.
"""

from __future__ import annotations

import secrets

import pytest

from gateway.config import checar_token


@pytest.mark.parametrize("token", ["dev-token", "change-me", "", "curto", "a" * 31])
def test_exposto_recusa_token_fraco(token):
    with pytest.raises(RuntimeError, match="DEVICE_TOKEN"):
        checar_token(token, exigir_forte=True)


def test_exposto_aceita_token_sorteado():
    checar_token(secrets.token_urlsafe(32), exigir_forte=True)


@pytest.mark.parametrize("token", ["dev-token", "change-me"])
def test_no_pc_o_token_de_desenvolvimento_continua_valendo(token):
    checar_token(token, exigir_forte=False)
