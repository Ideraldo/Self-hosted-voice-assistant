"""Gateway process entrypoint: uvicorn gateway.main:app"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv

load_dotenv()  # before the config dataclasses read the environment

import hmac  # noqa: E402

from fastapi import FastAPI, Header, HTTPException, Request, Response, WebSocket  # noqa: E402
from pydantic import BaseModel  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse  # noqa: E402

from gateway.api.session import Session  # noqa: E402
from gateway.config import LLMConfig, checar_token, config  # noqa: E402
from gateway.llm.anthropic import BASE_URL as ANTHROPIC_URL  # noqa: E402
from gateway.llm.anthropic import AnthropicProvider  # noqa: E402
from gateway.llm.base import LLMProvider  # noqa: E402
from gateway.llm.fallback import FallbackProvider  # noqa: E402
from gateway.llm.ollama import OllamaProvider  # noqa: E402
from gateway.llm.openai_compat import OpenAICompatProvider  # noqa: E402
from gateway.metricas import ARQUIVO, ler, metricas, resumo  # noqa: E402
from gateway.painel import SENHA_MINIMA, cabecalhos, montar, senha_certa  # noqa: E402
from gateway.stt.ouvido import AUDIO_MAX, OuvidoDoServidor, OuvidoIndisponivel  # noqa: E402
from gateway.tts.voz import VozDoServidor, VozIndisponivel, comprimir  # noqa: E402
from gateway.tools import (  # noqa: E402
    Brave,
    DuckDuckGo,
    Clima,
    Financas,
    Lancador,
    Leitor,
    SearchProvider,
    SpotifyClient,
)

from gateway.tools.mcp_client import build_mcp_client  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

class _SemSaude(logging.Filter):
    """O Docker chama /health a cada 30 s, e isso enterrava o resto do log."""

    def filter(self, registro: logging.LogRecord) -> bool:
        return "/health" not in registro.getMessage()


logging.getLogger("uvicorn.access").addFilter(_SemSaude())

# Antes de qualquer coisa subir: exposto com o token de exemplo, nem comeca.
checar_token(
    config.device_token,
    os.getenv("GATEWAY_REQUIRE_STRONG_TOKEN", "0").strip().lower() in ("1", "true", "on", "yes"),
)

#: Tarefas soltas. O asyncio só guarda referência fraca, e tarefa sem dono some.
_soltas: set[asyncio.Task] = set()


def _soltar(coro) -> None:
    tarefa = asyncio.create_task(coro)
    _soltas.add(tarefa)
    tarefa.add_done_callback(_soltas.discard)


async def _preparar_modelos() -> None:
    # Um depois do outro: na VPS de um núcleo, juntos os dois demoram mais. O
    # ouvido primeiro, porque é o primeiro que a próxima fala usa.
    for modelo in (ouvido, voz):
        if modelo is not None:
            await modelo.preparar()


#: De quanto em quanto tempo o resumo das últimas 24 h vai para o log.
RESUMO_A_CADA_S = 6 * 3600


async def _resumir() -> None:
    """O resumo no log: dá para ler pelo painel da Hostinger, sem entrar na VPS."""
    while True:
        await asyncio.sleep(RESUMO_A_CADA_S)
        if ARQUIVO.exists():
            desde = datetime.now().astimezone() - timedelta(hours=24)
            logging.info("ultimas 24 h:\n%s", resumo(await asyncio.to_thread(ler, ARQUIVO, desde)))


@asynccontextmanager
async def _subida(_: FastAPI):
    """Carrega ouvido e voz em segundo plano: quem pagava era a primeira fala."""
    metricas.ligar(fuso=config.timezone, limite=config.limite_diario_usd)
    if config.painel_senha and len(config.painel_senha) < SENHA_MINIMA:
        logging.warning("painel desligado: PAINEL_SENHA precisa de %d caracteres", SENHA_MINIMA)
    _soltar(_preparar_modelos())
    _soltar(_resumir())
    yield


app = FastAPI(title="Ideraldinho gateway", lifespan=_subida)

WEB = Path(__file__).parent / "web"


def descrever_llm(c: LLMConfig) -> str:
    """Quem responde, para o log e o `/health`: provedor, modelo e host.

    O host entra porque `openai-compat` sozinho não diz com quem se fala. Sai
    só o nome da máquina, nunca a URL inteira nem a chave: há quem ponha
    credencial no endereço.
    """
    if c.provider == "ollama":
        return f"ollama:{c.model}"
    padrao = ANTHROPIC_URL if c.provider == "anthropic" else ""
    return f"{c.provider}:{c.model}@{urlsplit(c.base_url or padrao).hostname}"


def _esforco(c: LLMConfig) -> str | None:
    """Quanto o Claude raciocina antes de falar, se o `.env` não disser.

    O Haiku 5.5 raciocina por padrão, no nível médio, e raciocínio é silêncio
    (D20). `low` é o que a documentação recomenda para conversa e ferramenta
    curta. Só para ele: modelo mais velho recusa o campo.
    """
    return c.reasoning_effort or ("low" if "haiku-5" in c.model else None)


def _um_llm(c: LLMConfig) -> LLMProvider:
    if c.provider == "ollama":
        return OllamaProvider(
            base_url=c.base_url or config.ollama_url,
            model=c.model,
            timeout=config.llm_timeout,
            think=config.llm_think,
        )
    if c.provider == "openai-compat":
        if not c.base_url:
            raise ValueError("LLM_PROVIDER=openai-compat precisa de LLM_BASE_URL")
        return OpenAICompatProvider(
            base_url=c.base_url,
            model=c.model,
            api_key=c.api_key,
            timeout=config.llm_timeout,
            reasoning_effort=c.reasoning_effort,
            temperature=c.temperature,
            extra_body=c.extra_body,
        )
    if c.provider == "anthropic":
        if not c.api_key:
            raise ValueError("LLM_PROVIDER=anthropic precisa de LLM_API_KEY")
        return AnthropicProvider(
            model=c.model,
            api_key=c.api_key,
            base_url=c.base_url,
            timeout=config.llm_timeout,
            effort=_esforco(c),
            temperature=c.temperature,
            extra_body=c.extra_body,
        )
    raise ValueError(f"unknown LLM_PROVIDER {c.provider!r}")


def build_llm(
    principal: LLMConfig = config.llm, reserva: LLMConfig | None = config.llm_fallback
) -> LLMProvider:
    """The only place that knows which provider is active (plan section 6)."""
    if reserva is None:
        return _um_llm(principal)
    return FallbackProvider(
        [(descrever_llm(c), _um_llm(c)) for c in (principal, reserva)],
        primeiro_delta=config.llm_first_delta_timeout,
    )


def build_spotify() -> SpotifyClient | None:
    """O cliente do Spotify, ou None se não houver como usá-lo.

    Duas condições, e as duas importam: credenciais no `.env` **e** o refresh
    token em disco (`python -m gateway.tools.spotify_auth`). Faltando qualquer
    uma, as ferramentas de música não são declaradas ao modelo -- oferecer uma
    ferramenta que vai falhar é pior que não ter ferramenta.
    """
    if not (config.spotify_client_id and config.spotify_client_secret):
        logging.info("spotify: sem credenciais no .env; ferramentas de musica desligadas")
        return None
    client = SpotifyClient(
        client_id=config.spotify_client_id,
        client_secret=config.spotify_client_secret,
        token_path=config.spotify_token_path,
        market=config.spotify_market,
        preferido=config.spotify_device,
    )
    if not client.authorized:
        logging.warning(
            "spotify: falta autorizar -- rode `python -m gateway.tools.spotify_auth`"
        )
        return None
    logging.info("spotify: ferramentas de musica ligadas")
    return client


def build_search() -> SearchProvider | None:
    """O provedor de busca, ou None se não houver como usá-lo.

    O padrão (`duckduckgo`) não precisa de nada: é o que garante que a
    fundamentação funcione numa instalação limpa. `brave` precisa de chave, e
    sem ela a ferramenta é desligada em vez de falhar em uso -- oferecer uma
    ferramenta que vai dar erro é pior que não ter ferramenta (D19).
    """
    escolhido = config.search_provider.lower()
    if escolhido in ("none", "off", ""):
        logging.info("busca: desligada por configuracao")
        return None
    if escolhido == "brave":
        if not config.search_api_key:
            logging.warning("busca: SEARCH_PROVIDER=brave sem SEARCH_API_KEY; desligada")
            return None
        logging.info("busca: brave")
        return Brave(api_key=config.search_api_key)
    if escolhido == "duckduckgo":
        try:
            import ddgs  # noqa: F401
        except ImportError:
            logging.warning("busca: falta `pip install ddgs`; desligada")
            return None
        logging.info("busca: duckduckgo")
        return DuckDuckGo(regiao=config.search_region)
    logging.warning("busca: SEARCH_PROVIDER=%r desconhecido; desligada", escolhido)
    return None


def build_clima() -> Clima | None:
    """A previsao do tempo, ou None se foi desligada.

    Ligada por padrao: nao pede chave nem conta, entao nao ha instalacao em
    que ela nao possa funcionar.
    """
    cidade = config.weather_city.strip()
    if cidade.lower() in ("", "off", "none"):
        logging.info("clima: desligado por configuracao")
        return None
    logging.info("clima: open-meteo, cidade de casa %s", cidade)
    return Clima(cidade_padrao=cidade, pais=config.weather_country.upper())


# Um cliente so para perguntar e lancar: o token gira, e dois donos brigariam.
mcp_financas = build_mcp_client(config.financas_mcp_url.strip(), config.financas_token_path)


def build_financas() -> Financas | None:
    """As perguntas ao Rui Finance, ou None sem endereco ou sem autorizacao."""
    mcp = mcp_financas
    if mcp is None:
        if config.financas_mcp_url.strip():
            logging.warning(
                "financas: falta autorizar -- rode `python -m gateway.tools.financas_auth`"
            )
        else:
            logging.info("financas: sem FINANCAS_MCP_URL; desligadas")
        return None
    logging.info("financas: ligadas")
    return Financas(mcp, config.timezone)


def novo_lancador() -> Lancador | None:
    """Um por conexao: o "sim" vale para a pergunta feita naquele aparelho."""
    if mcp_financas is None or config.financas_limite <= 0:
        return None
    return Lancador(
        mcp_financas,
        Path(config.financas_token_path).with_name("gastos_por_voz.jsonl"),
        fuso=config.timezone,
        metodo_padrao=config.financas_metodo_padrao,
        limite=Decimal(str(config.financas_limite)),
    )


def build_leitor() -> Leitor | None:
    """O leitor da primeira página, ou None se ninguém pediu.

    Separado do provedor de propósito: ler a página é ortogonal a quem buscou, e
    quem precisar cortar segundos do turno desliga a leitura sem perder a busca.
    """
    if not config.search_read_page:
        logging.info("busca: leitura da primeira pagina desligada")
        return None
    logging.info("busca: leitura da primeira pagina ligada")
    return Leitor()


# Um provedor para o processo inteiro, e não um por conexão: configuração errada
# aparece na subida em vez de no primeiro "oi", a conexão HTTP com a API é
# reaproveitada, e o reserva lembra entre uma sessão e outra que o principal
# caiu há pouco.
llm = build_llm()
logging.info(
    "llm: %s", " -> ".join(descrever_llm(c) for c in (config.llm, config.llm_fallback) if c)
)
spotify = build_spotify()
search = build_search()
leitor = build_leitor() if search is not None else None
clima = build_clima()
financas = build_financas()


@app.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "ok",
        "llm": descrever_llm(config.llm),
        "llm_reserva": descrever_llm(config.llm_fallback) if config.llm_fallback else "off",
        "spotify": "on" if spotify is not None else "off",
        "busca": getattr(search, "nome", "off"),
        "leitura": "on" if leitor is not None else "off",
        "clima": clima.cidade_padrao if clima is not None else "off",
        "financas": "on" if financas is not None else "off",
        "voz_web": voz.nome if voz is not None else "off",
        "ouvido_web": ouvido.nome if ouvido is not None else "off",
    }


@app.get("/app", include_in_schema=False)
async def cliente_web() -> FileResponse:
    """O cliente web: a pagina que faz as vezes do aparelho no celular.

    A pagina e publica e nao guarda segredo nenhum; quem autentica e o
    WebSocket, com o mesmo DEVICE_TOKEN do aparelho.
    """
    return FileResponse(
        WEB / "index.html",
        media_type="text/html; charset=utf-8",
        # A pagina muda a cada deploy, e um celular com a versao velha em cache
        # fala um protocolo que o gateway ja nao fala.
        headers={"Cache-Control": "no-store"},
    )


def _exigir_senha(authorization: str) -> None:
    """404 sem senha configurada, 401 com a errada: o navegador abre a caixa de login."""
    if len(config.painel_senha) < SENHA_MINIMA:
        raise HTTPException(status_code=404)
    if not senha_certa(authorization, config.painel_senha):
        raise HTTPException(
            status_code=401, detail="senha", headers={"WWW-Authenticate": 'Basic realm="Ideraldinho"'}
        )


@app.get("/painel", include_in_schema=False)
async def painel(authorization: str = Header(default="")) -> FileResponse:
    _exigir_senha(authorization)
    return FileResponse(WEB / "painel.html", media_type="text/html; charset=utf-8", headers=cabecalhos())


@app.get("/painel/dados", include_in_schema=False)
async def painel_dados(dias: int = 7, authorization: str = Header(default="")) -> Response:
    _exigir_senha(authorization)
    dados = await asyncio.to_thread(
        montar, ARQUIVO, min(max(dias, 1), 90), config.timezone, config.limite_diario_usd
    )
    return JSONResponse(dados, headers=cabecalhos())


voz = (
    VozDoServidor(config.web_tts_voice, Path(config.web_tts_dir))
    if config.web_tts_voice.strip()
    else None
)


ouvido = (
    OuvidoDoServidor(
        config.web_stt_model, Path(config.web_stt_dir), vocabulario=config.web_stt_vocabulario
    )
    if config.web_stt_model.strip()
    else None
)


def _exigir_token(recebido: str) -> None:
    if not hmac.compare_digest(recebido.encode(), config.device_token.encode()):
        raise HTTPException(status_code=401, detail="token invalido")


@app.post("/stt", include_in_schema=False)
async def ouvir(
    request: Request, x_device_token: str = Header(default=""), x_caixinha: str = Header(default="")
) -> dict[str, str]:
    """A fala gravada vira texto. O corpo do pedido e o arquivo de audio.

    Devolve {"text": ""} quando nao havia fala: silencio nao e erro.
    """
    _exigir_token(x_device_token)
    if ouvido is None:
        raise HTTPException(status_code=503, detail="ouvido do servidor desligado")
    # O tamanho e conferido antes de ler: um corpo enorme nao chega a memoria.
    if int(request.headers.get("content-length") or 0) > AUDIO_MAX:
        raise HTTPException(status_code=413, detail="audio grande demais")
    metricas.caixinha(x_caixinha)
    # Enquanto o ouvido trabalha, o modelo já acorda.
    aquecer = getattr(llm, "aquecer", None)
    if aquecer is not None:
        _soltar(aquecer())
    audio = await request.body()
    inicio = time.perf_counter()
    try:
        texto = await ouvido.texto(audio)
        metricas.ouviu(texto, stt_ms=round((time.perf_counter() - inicio) * 1000), **ouvido.ultima)
        return {"text": texto}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OuvidoIndisponivel as exc:
        metricas.erro("ouvido", exc)
        # 503, e nao 500: a pagina le isto como "use o reconhecimento do navegador".
        raise HTTPException(status_code=503, detail=str(exc)) from exc


class Fala(BaseModel):
    text: str
    formato: str = "wav"  # "adpcm" e o que a caixinha pede


def _anotar_caixinha(estado: str) -> None:
    """Sinal do Wi-Fi, memoria e falhas, que a caixinha conta em cada pedido."""
    metricas.caixinha(estado)
    if estado:
        logging.info("caixinha: %s", "".join(c for c in estado[:120] if c.isprintable()))


@app.post("/tts", include_in_schema=False)
async def falar(
    fala: Fala, x_device_token: str = Header(default=""), x_caixinha: str = Header(default="")
) -> Response:
    """Uma frase em WAV, para o cliente web tocar.

    O token vai no cabecalho, e nao na URL: URL acaba em log de proxy e em
    historico de navegador. E o mesmo DEVICE_TOKEN do WebSocket, porque quem
    pode conversar pode ouvir a resposta.
    """
    _exigir_token(x_device_token)
    _anotar_caixinha(x_caixinha)
    if voz is None:
        raise HTTPException(status_code=503, detail="voz do servidor desligada")
    inicio = time.perf_counter()
    try:
        audio = await voz.wav(fala.text)
        if fala.formato == "adpcm":
            audio = await asyncio.to_thread(comprimir, audio)
        metricas.sintetizou(fala.text, (time.perf_counter() - inicio) * 1000)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except VozIndisponivel as exc:
        metricas.erro("voz", exc)
        # 503, e nao 500: a pagina le isto como "use a voz do navegador".
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return Response(content=audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    session = Session(
        websocket=websocket,
        llm=llm,
        expected_token=config.device_token,
        spotify=spotify,
        search=search,
        leitor=leitor,
        clima=clima,
        financas=financas,
        lancador=novo_lancador(),
        fuso=config.timezone,
        reabrir_em_pergunta=config.reabrir_em_pergunta,
        conversa_expira_s=config.conversa_expira_s,
        # Com reserva, quem tenta de novo é o `FallbackProvider`, no outro
        # provedor; repetir a fila inteira aqui pagaria as duas esperas em dobro.
        llm_retries=config.llm_retries if config.llm_fallback is None else 0,
    )
    await session.run()
