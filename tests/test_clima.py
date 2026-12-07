"""A previsao do tempo e o relogio.

Nada aqui toca a rede: a Open-Meteo e um `httpx.MockTransport`. O que se testa
e o que quebra em uso -- cidade que nao existe, rede fora, JSON com coluna
faltando -- e a regra que vale para toda ferramenta: **nunca levantar para
dentro do turno**.
"""

from __future__ import annotations

from datetime import datetime

import httpx
import pytest

from gateway.tools.clima import (
    CLIMA_TOOL_NAMES,
    Clima,
    Lugar,
    condicao,
    executar_clima,
    formatar_agora,
    formatar_previsao,
)

GEO = {
    "results": [
        {"name": "Santos", "admin1": "Lisboa", "country": "Portugal", "country_code": "PT",
         "latitude": 38.7, "longitude": -9.1},
        {"name": "Santos", "admin1": "Sao Paulo", "country": "Brasil", "country_code": "BR",
         "latitude": -23.96, "longitude": -46.33},
    ]
}

PREVISAO = {
    "current": {"temperature_2m": 23.4, "apparent_temperature": 25.1, "weather_code": 2},
    "daily": {
        "time": ["2026-12-06", "2026-12-07", "2026-12-08"],
        "weather_code": [3, 63, 0],
        "temperature_2m_max": [27.6, 24.2, 30.0],
        "temperature_2m_min": [18.4, 17.5, 19.0],
        "precipitation_probability_max": [20, 85, 0],
        "precipitation_sum": [0.0, 12.3, 0.0],
    },
}


def transporte(geo=GEO, previsao=PREVISAO, pedidos=None, erro=None):
    def responder(request: httpx.Request) -> httpx.Response:
        if pedidos is not None:
            pedidos.append(request)
        if erro:
            raise erro
        if "geocoding" in request.url.host:
            return httpx.Response(200, json=geo)
        return httpx.Response(200, json=previsao)

    return httpx.MockTransport(responder)


def clima(**kw) -> Clima:
    return Clima(cidade_padrao="Sao Paulo", transport=transporte(**kw))


class TestPrevisao:
    async def test_amanha_vem_rotulado_e_com_os_numeros(self):
        texto = await executar_clima(clima(), "previsao_do_tempo", {})
        linha = next(x for x in texto.splitlines() if x.startswith("Amanha"))
        assert "segunda-feira, 7 de dezembro" in linha
        assert "minima de 18" in linha and "maxima de 24" in linha
        assert "chuva" in linha and "85 por cento" in linha
        assert "12 milimetros" in linha

    async def test_agora_e_hoje_aparecem(self):
        texto = await executar_clima(clima(), "previsao_do_tempo", {})
        assert "Agora: 23 graus, sensacao de 25, parcialmente nublado." in texto
        assert "Hoje (domingo, 6 de dezembro)" in texto

    async def test_sem_cidade_vale_a_de_casa(self):
        pedidos: list[httpx.Request] = []
        await executar_clima(clima(pedidos=pedidos), "previsao_do_tempo", {})
        assert pedidos[0].url.params["name"] == "Sao Paulo"

    async def test_entre_homonimas_ganha_a_do_pais_de_casa(self):
        pedidos: list[httpx.Request] = []
        texto = await executar_clima(
            clima(pedidos=pedidos), "previsao_do_tempo", {"cidade": "Santos"}
        )
        assert "Santos, Sao Paulo" in texto
        assert pedidos[1].url.params["latitude"] == "-23.96"

    async def test_cidade_de_fora_leva_o_pais_no_nome(self):
        geo = {"results": [GEO["results"][0]]}
        texto = await executar_clima(clima(geo=geo), "previsao_do_tempo", {"cidade": "Santos"})
        assert "Portugal" in texto.splitlines()[0]

    async def test_a_cidade_e_localizada_uma_vez_so(self):
        pedidos: list[httpx.Request] = []
        c = clima(pedidos=pedidos)
        await executar_clima(c, "previsao_do_tempo", {})
        await executar_clima(c, "previsao_do_tempo", {})
        assert sum("geocoding" in p.url.host for p in pedidos) == 1

    async def test_cidade_inexistente_vira_frase(self):
        texto = await executar_clima(clima(geo={}), "previsao_do_tempo", {"cidade": "Xyzzy"})
        assert texto == "falhou: nao encontrei a cidade Xyzzy"

    async def test_rede_fora_nao_levanta(self):
        texto = await executar_clima(
            clima(erro=httpx.ConnectError("sem rede")), "previsao_do_tempo", {}
        )
        assert texto.startswith("falhou:")

    async def test_sem_cliente_a_ferramenta_avisa(self):
        assert (await executar_clima(None, "previsao_do_tempo", {})).startswith("falhou:")

    def test_coluna_faltando_nao_quebra(self):
        dados = {"daily": {"time": ["2026-12-06"], "temperature_2m_max": [30]}}
        texto = formatar_previsao(Lugar("X", 0, 0), dados)
        assert "maxima de 30" in texto and "minima de ?" in texto

    def test_previsao_vazia_e_falha(self):
        assert formatar_previsao(Lugar("X", 0, 0), {}).startswith("falhou:")

    def test_codigo_desconhecido_nao_vira_numero(self):
        assert condicao(1234) == "tempo instavel"
        assert condicao(None) == "tempo instavel"


class TestRelogio:
    def test_frase(self):
        assert formatar_agora(datetime(2026, 12, 6, 22, 5)) == (
            "Agora sao 22 horas e 5 minutos de domingo, 6 de dezembro de 2026."
        )

    async def test_funciona_sem_cliente_de_clima(self):
        texto = await executar_clima(None, "data_e_hora", {})
        assert texto.startswith("Agora sao")

    async def test_fuso_invalido_nao_derruba(self):
        texto = await executar_clima(None, "data_e_hora", {}, fuso="Marte/Olympus")
        assert texto.startswith("Agora sao")

    async def test_o_fuso_e_o_configurado(self):
        tokio = await executar_clima(None, "data_e_hora", {}, fuso="Asia/Tokyo")
        sp = await executar_clima(None, "data_e_hora", {}, fuso="America/Sao_Paulo")
        assert tokio != sp


def test_nomes():
    assert CLIMA_TOOL_NAMES == {"previsao_do_tempo", "data_e_hora"}


@pytest.mark.parametrize("nome", ["outra_coisa"])
async def test_ferramenta_desconhecida(nome):
    assert (await executar_clima(clima(), nome, {})).startswith("falhou:")


class TestNaSessao:
    """As ferramentas pelo caminho inteiro: declaradas, executadas, redigidas."""

    @staticmethod
    def _llm(ferramenta: str):
        from gateway.llm.base import Delta

        class LLM:
            def __init__(self) -> None:
                self.rodadas: list[tuple[list, list]] = []

            async def respond(self, history, tools):
                self.rodadas.append((list(history), list(tools)))
                if len(self.rodadas) == 1:
                    yield Delta(tool_name=ferramenta, tool_args={})
                    return
                yield Delta(text="Amanha faz 24 graus.")

        return LLM()

    async def test_a_previsao_volta_para_o_modelo_redigir(self):
        from gateway.api.session import Session
        from tests.test_session_protocol import FakeDeviceSocket

        llm = self._llm("previsao_do_tempo")
        socket = FakeDeviceSocket(["qual a temperatura amanha"])
        await Session(websocket=socket, llm=llm, expected_token="t", clima=clima()).run()

        assert len(llm.rodadas) == 2  # nao-terminal: ha segunda rodada
        material = [m.content for m in llm.rodadas[1][0] if m.role == "tool"]
        assert "Amanha (segunda-feira, 7 de dezembro)" in material[0]
        finais = [m["text"] for m in socket.textos if m["type"] == "transcript" and m["role"] == "assistant" and m.get("final")]
        assert finais == ["Amanha faz 24 graus."]

    async def test_sem_cliente_so_o_relogio_e_declarado(self):
        from gateway.api.session import Session
        from tests.test_session_protocol import FakeDeviceSocket

        llm = self._llm("data_e_hora")
        socket = FakeDeviceSocket(["que horas sao"])
        await Session(websocket=socket, llm=llm, expected_token="t").run()

        nomes = {t.name for t in llm.rodadas[0][1]}
        assert "data_e_hora" in nomes and "previsao_do_tempo" not in nomes
        material = [m.content for m in llm.rodadas[1][0] if m.role == "tool"]
        assert "Agora sao" in material[0]
