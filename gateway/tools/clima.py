"""Previsao do tempo e relogio: as duas perguntas que a busca nao responde.

"Qual a temperatura amanha?" ia para `buscar_na_internet`, e a busca e a
ferramenta errada para isso por dois motivos medidos em 06/12/2026:

- na VPS os buscadores gratuitos recusam IP de datacenter (429 ou vazio), entao
  a pergunta mais comum de um assistente de mesa ficava sem resposta;
- mesmo quando a busca funciona, ela devolve trecho de pagina de previsao, que
  e texto de ontem com numero de hoje. Previsao e dado, nao pagina.

A fonte e a Open-Meteo: sem chave, sem conta, uma chamada `httpx` (D15), e
atende IP de datacenter. O uso gratuito dela e para fim nao comercial, que e o
caso de um aparelho pessoal.

O relogio existe porque o prompt de sistema e fixo (o cache de prefixo pesa
mais na conta que o modelo), entao o modelo **nao sabe que dia e hoje**. Sem
ferramenta ele chuta, e chuta com confianca.

As duas sao **nao-terminais**, como a busca: devolvem material, e quem redige a
frase e o modelo. "Vai chover?", "preciso de casaco?" e "que dia cai sexta?" sao
perguntas diferentes em cima do mesmo dado.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx

from gateway.llm.base import Tool

log = logging.getLogger("ideraldinho.clima")

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

#: Uma semana: e ate onde "sabado que vem" alcanca, e depois disso previsao
#: diaria e mais palpite do que dado.
DIAS = 7

DIAS_DA_SEMANA = ["segunda-feira", "terca-feira", "quarta-feira", "quinta-feira",
                  "sexta-feira", "sabado", "domingo"]
MESES = ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro"]

#: Codigos WMO que a Open-Meteo devolve, ja em palavra de gente. O que nao
#: estiver aqui vira "tempo instavel": melhor vago do que um numero lido em voz
#: alta.
CONDICOES = {
    0: "ceu limpo",
    1: "poucas nuvens",
    2: "parcialmente nublado",
    3: "nublado",
    45: "neblina",
    48: "neblina",
    51: "garoa fraca",
    53: "garoa",
    55: "garoa forte",
    56: "garoa gelada",
    57: "garoa gelada",
    61: "chuva fraca",
    63: "chuva",
    65: "chuva forte",
    66: "chuva gelada",
    67: "chuva gelada",
    71: "neve fraca",
    73: "neve",
    75: "neve forte",
    77: "neve",
    80: "pancadas de chuva fracas",
    81: "pancadas de chuva",
    82: "pancadas de chuva fortes",
    85: "pancadas de neve",
    86: "pancadas de neve",
    95: "trovoadas",
    96: "trovoadas com granizo",
    99: "trovoadas com granizo",
}


def condicao(codigo: object) -> str:
    try:
        return CONDICOES.get(int(codigo), "tempo instavel")  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "tempo instavel"


def por_extenso(dia: date) -> str:
    return f"{DIAS_DA_SEMANA[dia.weekday()]}, {dia.day} de {MESES[dia.month - 1]}"


@dataclass(frozen=True)
class Lugar:
    nome: str
    latitude: float
    longitude: float


class Clima:
    """O cliente da Open-Meteo. Um por processo, como os outros."""

    nome = "open-meteo"

    def __init__(
        self,
        cidade_padrao: str,
        pais: str = "BR",
        timeout: float = 8.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.cidade_padrao = cidade_padrao
        self._pais = pais
        self._timeout = timeout
        self._transport = transport
        # A cidade de casa e perguntada todo dia e nao muda de lugar.
        self._lugares: dict[str, Lugar] = {}

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport)

    async def localizar(self, cidade: str) -> Lugar | None:
        chave = cidade.strip().lower()
        if chave in self._lugares:
            return self._lugares[chave]
        async with self._client() as client:
            r = await client.get(
                GEOCODING_URL,
                params={"name": cidade.strip(), "count": 5, "language": "pt", "format": "json"},
            )
        r.raise_for_status()
        achados = r.json().get("results") or []
        if not achados:
            return None
        # "Santos" existe em mais de um pais. Entre os candidatos, o do pais de
        # casa ganha; sem nenhum, vale o primeiro, que e o mais populoso.
        escolhido = next(
            (a for a in achados if a.get("country_code") == self._pais), achados[0]
        )
        partes = [escolhido.get("name"), escolhido.get("admin1")]
        if escolhido.get("country_code") != self._pais:
            partes.append(escolhido.get("country"))
        lugar = Lugar(
            nome=", ".join(p for p in partes if p),
            latitude=float(escolhido["latitude"]),
            longitude=float(escolhido["longitude"]),
        )
        self._lugares[chave] = lugar
        return lugar

    async def previsao(self, lugar: Lugar) -> dict:
        async with self._client() as client:
            r = await client.get(
                FORECAST_URL,
                params={
                    "latitude": lugar.latitude,
                    "longitude": lugar.longitude,
                    "current": "temperature_2m,apparent_temperature,weather_code",
                    "daily": (
                        "weather_code,temperature_2m_max,temperature_2m_min,"
                        "precipitation_probability_max,precipitation_sum"
                    ),
                    # A hora do lugar, e nao a do servidor: "amanha" em Toquio
                    # comeca doze horas antes do amanha da VPS.
                    "timezone": "auto",
                    "forecast_days": DIAS,
                },
            )
        r.raise_for_status()
        return r.json()


CLIMA_TOOLS: list[Tool] = [
    Tool(
        name="previsao_do_tempo",
        description=(
            "Consulta a previsao do tempo: temperatura de agora, minima, maxima e "
            "chance de chuva de hoje e dos proximos dias. Use SEMPRE para perguntas "
            "sobre tempo, temperatura, chuva, frio, calor ou se precisa de casaco ou "
            "guarda-chuva. Nao use a busca na internet para isso."
        ),
        parameters={
            "type": "object",
            "properties": {
                "cidade": {
                    "type": "string",
                    "description": (
                        "Nome da cidade. Omita quando a pessoa nao disser cidade: "
                        "vale a cidade de casa."
                    ),
                }
            },
        },
    ),
    Tool(
        name="data_e_hora",
        description=(
            "Diz a data e a hora de agora. Use SEMPRE que perguntarem que horas sao, "
            "que dia e hoje, o dia da semana, ou quando a resposta depender da data "
            "de hoje. Voce nao sabe a data sem esta ferramenta."
        ),
        parameters={"type": "object", "properties": {}},
    ),
]

CLIMA_TOOL_NAMES = frozenset(t.name for t in CLIMA_TOOLS)


def _numero(valor: object) -> str:
    """Temperatura sem casa decimal: ninguem fala "vinte e tres virgula quatro"."""
    try:
        return str(round(float(valor)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "?"


def formatar_previsao(lugar: Lugar, dados: dict) -> str:
    """A previsao como o modelo vai le-la: uma linha por dia, com o dia nomeado.

    O rotulo "hoje"/"amanha" vai escrito porque o modelo nao sabe a data: sem
    ele, "amanha" seria uma conta que ele faria de cabeca, e errada.
    """
    linhas = [f"Previsao do tempo para {lugar.nome}."]

    agora = dados.get("current") or {}
    if agora.get("temperature_2m") is not None:
        linha = f"Agora: {_numero(agora.get('temperature_2m'))} graus"
        if agora.get("apparent_temperature") is not None:
            linha += f", sensacao de {_numero(agora.get('apparent_temperature'))}"
        linhas.append(f"{linha}, {condicao(agora.get('weather_code'))}.")

    diario = dados.get("daily") or {}
    datas = diario.get("time") or []

    def coluna(nome: str) -> list:
        valores = diario.get(nome) or []
        return list(valores) + [None] * (len(datas) - len(valores))

    codigos = coluna("weather_code")
    maximas = coluna("temperature_2m_max")
    minimas = coluna("temperature_2m_min")
    chances = coluna("precipitation_probability_max")
    chuvas = coluna("precipitation_sum")

    for i, texto in enumerate(datas):
        try:
            dia = date.fromisoformat(texto)
        except (TypeError, ValueError):
            continue
        rotulo = {0: "Hoje", 1: "Amanha"}.get(i)
        nome = f"{rotulo} ({por_extenso(dia)})" if rotulo else por_extenso(dia).capitalize()
        linha = (
            f"{nome}: minima de {_numero(minimas[i])} e maxima de "
            f"{_numero(maximas[i])} graus, {condicao(codigos[i])}"
        )
        if chances[i] is not None:
            linha += f", {_numero(chances[i])} por cento de chance de chuva"
        try:
            if chuvas[i] is not None and float(chuvas[i]) >= 1:
                linha += f", {_numero(chuvas[i])} milimetros previstos"
        except (TypeError, ValueError):
            pass
        linhas.append(linha + ".")

    if len(linhas) == 1:
        return "falhou: a previsao veio vazia"
    return "\n".join(linhas)


def formatar_agora(agora: datetime) -> str:
    return (
        f"Agora sao {agora.hour} horas e {agora.minute} minutos de "
        f"{por_extenso(agora.date())} de {agora.year}."
    )


async def executar_clima(
    clima: Clima | None,
    name: str,
    args: dict,
    fuso: str = "America/Sao_Paulo",
    agora: datetime | None = None,
) -> str:
    """Executa e devolve material para o modelo redigir. Nunca levanta."""
    if name == "data_e_hora":
        try:
            momento = agora or datetime.now(ZoneInfo(fuso))
        except Exception:  # noqa: BLE001 -- fuso invalido no .env nao derruba o turno
            log.warning("fuso %r invalido; usando o relogio do servidor", fuso)
            momento = datetime.now()
        return formatar_agora(momento)

    if name != "previsao_do_tempo":
        return f"falhou: ferramenta desconhecida {name}"
    if clima is None:
        return "falhou: a previsao do tempo nao esta configurada"

    cidade = str(args.get("cidade") or "").strip() or clima.cidade_padrao
    try:
        lugar = await clima.localizar(cidade)
        if lugar is None:
            return f"falhou: nao encontrei a cidade {cidade}"
        dados = await clima.previsao(lugar)
    except Exception as exc:  # noqa: BLE001 -- rede e JSON torto nao derrubam o turno
        log.warning("previsao do tempo falhou (%s): %r", cidade, exc)
        return "falhou: nao consegui consultar a previsao do tempo agora"

    log.info("previsao do tempo: %s", lugar.nome)
    return formatar_previsao(lugar, dados)
