"""O ouvido no servidor, para o cliente web e para o aparelho fino.

O aparelho da Pi transcreve sozinho (D1). Este módulo existe para quem não
consegue: o cliente web, porque o reconhecimento de voz do Safari no iPhone
para de funcionar depois que a página toca áudio (o segundo turno nunca
chegava ao servidor), e o aparelho pequeno, que é um microcontrolador e só
sabe gravar e tocar.

O cliente grava a fala e manda o arquivo; aqui o faster-whisper devolve o
texto. É a segunda exceção consciente à D15 (a primeira é a voz, em
`gateway/tts/voz.py`), contida do mesmo jeito: o modelo só é importado e
carregado na primeira fala recebida.

O arquivo chega no formato que o navegador gravar (mp4/AAC no iPhone,
webm/Opus no Chrome). O faster-whisper decodifica os dois.
"""

from __future__ import annotations

import asyncio
import io
import logging
import time
from pathlib import Path

log = logging.getLogger("ideraldinho.ouvido")

#: Teto do arquivo de uma fala. Quinze segundos de AAC ou Opus não passam de
#: algumas centenas de KB; isto existe para um pedido malicioso não ocupar o
#: único núcleo da VPS transcrevendo uma hora de áudio.
AUDIO_MAX = 3 * 1024 * 1024

#: O Whisper inventa texto quando recebe silêncio ou ruído: são frases de
#: legenda que ele viu milhares de vezes no treino. Chegam inteiras, então dá
#: para reconhecê-las. O filtro de voz (VAD) barra a maioria antes; estas são
#: as que passam.
ALUCINACOES = (
    "legendas pela comunidade",
    "legenda adriana zanotto",
    "obrigado por assistir",
    "inscreva-se no canal",
    "amara.org",
)


class OuvidoIndisponivel(RuntimeError):
    """Não há como transcrever: pacote ausente, modelo ausente, download falhou."""


def limpar(texto: str) -> str:
    """Tira o que o modelo inventou no silêncio. Devolve "" se sobrar só isso."""
    texto = " ".join(texto.split())
    baixo = texto.lower()
    # Só frases curtas: numa fala longa de verdade, a pessoa pode ter dito
    # "obrigado por assistir" no meio, e aí não é invenção.
    if len(baixo) < 60 and any(a in baixo for a in ALUCINACOES):
        return ""
    return texto


#: O Whisper trabalha em 16 kHz mono.
TAXA = 16000


def decodificar(audio: bytes):
    """O arquivo gravado vira amostras float32 em 16 kHz mono.

    O faster-whisper sabe abrir arquivos sozinho, mas faz isso chamando o PyAV
    com um argumento que versões novas do PyAV não aceitam mais; a primeira
    transcrição na VPS morreu aí. Decodificar aqui, só com o que o PyAV mantém
    estável, tira essa dependência entre as versões dos dois pacotes.
    """
    import av
    import numpy as np

    pedacos = []
    with av.open(io.BytesIO(audio)) as arquivo:
        conversor = av.AudioResampler(format="s16", layout="mono", rate=TAXA)
        for quadro in arquivo.decode(audio=0):
            for convertido in conversor.resample(quadro):
                pedacos.append(convertido.to_ndarray().reshape(-1))
        for convertido in conversor.resample(None):  # o que ficou no conversor
            pedacos.append(convertido.to_ndarray().reshape(-1))
    if not pedacos:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(pedacos).astype(np.float32) / 32768.0


class OuvidoDoServidor:
    def __init__(
        self, modelo: str, diretorio: Path, beam_size: int = 1, vocabulario: str = ""
    ) -> None:
        self.nome = modelo
        self._dir = diretorio
        self._beam = beam_size
        # Palavras que o modelo tende a errar e que este assistente ouve o dia
        # todo: nomes de artista, "Spotify", "timer". O Whisper aceita um texto
        # de contexto, e ver a palavra escrita ali o inclina a reconhece-la.
        self._vocabulario = vocabulario.strip() or None
        self._modelo = None
        #: Duração e certeza da última fala, para as métricas.
        self.ultima: dict[str, float] = {}
        self._erro: str | None = None
        # Um núcleo só na VPS: uma transcrição por vez.
        self._fila = asyncio.Lock()

    def _carregar(self):
        """Importa o faster-whisper e carrega o modelo, baixando se faltar. Bloqueia."""
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise OuvidoIndisponivel("o pacote faster-whisper nao esta instalado") from exc
        opcoes = dict(device="cpu", compute_type="int8", download_root=str(self._dir))
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            try:
                return WhisperModel(self.nome, local_files_only=True, **opcoes)
            except Exception:  # noqa: BLE001 -- nao esta em disco ainda
                log.info("modelo %s nao esta em %s; baixando", self.nome, self._dir)
                return WhisperModel(self.nome, **opcoes)
        except Exception as exc:  # noqa: BLE001 -- rede, nome errado, disco
            raise OuvidoIndisponivel(f"nao consegui carregar o modelo {self.nome}: {exc}") from exc

    def _garantir_modelo(self) -> None:
        if self._modelo is None:
            inicio = time.perf_counter()
            self._modelo = self._carregar()
            log.info("modelo %s carregado em %.1fs", self.nome, time.perf_counter() - inicio)

    async def preparar(self) -> None:
        """Carrega o modelo antes da primeira fala, se ele já estiver em disco."""
        if self._erro or not self._dir.is_dir() or not any(self._dir.iterdir()):
            return
        async with self._fila:
            try:
                await asyncio.to_thread(self._garantir_modelo)
            except OuvidoIndisponivel as exc:
                self._erro = str(exc)
                log.warning("ouvido do servidor desligado: %s", exc)

    def _transcrever(self, audio: bytes) -> str:
        self.ultima = {}
        self._garantir_modelo()
        inicio = time.perf_counter()
        amostras = decodificar(audio)
        if amostras.size < TAXA // 4:  # menos de um quarto de segundo: nao ha fala
            return ""
        segmentos, info = self._modelo.transcribe(
            amostras,
            language="pt",
            beam_size=self._beam,
            # Corta o silêncio antes de transcrever: é mais rápido, e é o que
            # mais evita texto inventado.
            vad_filter=True,
            # Sem isto um trecho mal ouvido contamina os seguintes.
            condition_on_previous_text=False,
            initial_prompt=self._vocabulario,
            # Quando duvida do que ouviu, o Whisper refaz a transcrição: por
            # padrão até cinco vezes, com cinco candidatos em cada. Num núcleo
            # só isso são vários segundos, e a quinta não é melhor que a
            # segunda. Uma segunda chance, e o modelo pergunta se não fez sentido.
            temperature=(0.0, 0.4),
            best_of=1,
        )
        segmentos = list(segmentos)
        texto = limpar(" ".join(s.text.strip() for s in segmentos))
        self.ultima = {"audio_s": round(info.duration, 1)}
        certezas = [s.avg_logprob for s in segmentos if hasattr(s, "avg_logprob")]
        if certezas:
            self.ultima["certeza"] = round(min(certezas), 2)
        log.info(
            "[%.1fs de audio em %.2fs] %r", info.duration, time.perf_counter() - inicio, texto
        )
        return texto

    async def texto(self, audio: bytes) -> str:
        """O que foi dito, ou "" se não havia fala. Levanta `OuvidoIndisponivel`."""
        if not audio:
            return ""
        if len(audio) > AUDIO_MAX:
            raise ValueError("audio grande demais")
        if self._erro:
            raise OuvidoIndisponivel(self._erro)
        async with self._fila:
            try:
                return await asyncio.to_thread(self._transcrever, audio)
            except OuvidoIndisponivel as exc:
                self._erro = str(exc)
                log.warning("ouvido do servidor desligado: %s", exc)
                raise
            except Exception as exc:  # noqa: BLE001 -- arquivo que nao e audio
                log.warning("nao consegui ler o audio recebido: %s", exc)
                raise ValueError("nao consegui ler o audio") from exc
