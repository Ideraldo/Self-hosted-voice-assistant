"""A voz gerada no servidor, para o cliente web.

O aparelho sintetiza sozinho (D1), e isso não muda. Este módulo existe para o
cliente web: no iPhone a voz sintetizada pelo navegador fica muda depois que o
microfone é usado, e não há ajuste de página que resolva. Áudio pronto, tocado
como mídia comum, toca. Então para esse cliente o gateway gera o WAV e a página
só reproduz.

É uma exceção consciente à regra de que o gateway não carrega modelo (D15). O
custo fica contido: o Piper só é importado e a voz só é carregada na primeira
frase pedida, então um gateway cujo cliente nunca pede voz não paga nada, e os
testes não precisam do pacote instalado.

A voz é um arquivo `.onnx` do Piper. A padrão é baixada na primeira vez; a voz
treinada do dono entra copiando os dois arquivos dela para o diretório de
vozes e apontando `WEB_TTS_VOICE` para o nome.
"""

from __future__ import annotations

import asyncio
import io
import logging
import time
import wave
from collections import OrderedDict
from pathlib import Path

log = logging.getLogger("ideraldinho.voz")

#: Frases curtas se repetem ("Pronto.", "Não achei."). Guardar as últimas evita
#: sintetizar de novo o que acabou de ser dito.
CACHE_MAX = 64

#: Teto do texto de uma frase. A sessão já manda uma frase por vez; isto existe
#: para um pedido malicioso não ocupar o único núcleo da VPS por um minuto.
TEXTO_MAX = 600


def comprimir(wav: bytes) -> bytes:
    """O mesmo WAV em IMA ADPCM: um quarto do tamanho, para o Wi-Fi da caixinha.

    Em blocos de 512 bytes que se abrem sozinhos (firmware/main/adpcm.c): a
    placa toca enquanto baixa, sem biblioteca nenhuma.
    """
    import av

    saida = io.BytesIO()
    with av.open(io.BytesIO(wav)) as origem, av.open(saida, "w", format="wav") as destino:
        entrada = origem.streams.audio[0]
        taxa = entrada.codec_context.sample_rate
        fluxo = destino.add_stream(
            "adpcm_ima_wav", rate=taxa, layout="mono", options={"block_size": "512"}
        )
        conversor = av.AudioResampler(
            format=fluxo.codec_context.format, layout="mono", rate=taxa
        )
        for quadro in origem.decode(entrada):
            for pronto in conversor.resample(quadro):
                destino.mux(fluxo.encode(pronto))
        for pronto in conversor.resample(None):
            destino.mux(fluxo.encode(pronto))
        destino.mux(fluxo.encode(None))
    return saida.getvalue()


class VozIndisponivel(RuntimeError):
    """Não há como sintetizar: pacote ausente, voz ausente, download falhou."""


class VozDoServidor:
    def __init__(self, nome: str, diretorio: Path) -> None:
        self.nome = nome
        self._dir = diretorio
        self._voz = None
        self._erro: str | None = None
        # Um núcleo só na VPS: duas sínteses ao mesmo tempo deixam as duas
        # lentas. Em fila, a primeira frase sai antes.
        self._fila = asyncio.Lock()
        self._cache: OrderedDict[str, bytes] = OrderedDict()

    def _carregar(self):
        """Importa o Piper e carrega a voz, baixando-a se faltar. Bloqueia."""
        try:
            try:
                from piper_tts import PiperVoice
                from piper_tts.download_voices import download_voice
            except ImportError:  # versões anteriores à 1.9 usavam o nome antigo
                from piper import PiperVoice
                from piper.download_voices import download_voice
        except ImportError as exc:
            raise VozIndisponivel("o pacote piper-tts nao esta instalado") from exc

        modelo = self._dir / f"{self.nome}.onnx"
        if not modelo.exists() or not modelo.with_suffix(".onnx.json").exists():
            log.info("voz %s nao esta em %s; baixando", self.nome, self._dir)
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                download_voice(self.nome, self._dir)
            except Exception as exc:  # noqa: BLE001 -- rede, nome errado, disco
                raise VozIndisponivel(f"nao consegui baixar a voz {self.nome}: {exc}") from exc
        return PiperVoice.load(str(modelo))

    def _sintetizar(self, texto: str) -> bytes:
        if self._voz is None:
            self._voz = self._carregar()
            log.info("voz %s carregada", self.nome)
        saida = io.BytesIO()
        with wave.open(saida, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(self._voz.config.sample_rate)
            for pedaco in self._voz.synthesize(texto):
                wav.writeframes(pedaco.audio_int16_bytes)
        return saida.getvalue()

    async def preparar(self) -> None:
        """Carrega a voz antes da primeira frase, se ela já estiver em disco."""
        if (self._dir / f"{self.nome}.onnx").exists():
            try:
                await self.wav("Pronto.")
            except Exception as exc:  # noqa: BLE001 -- quem reclama é a primeira frase
                log.warning("nao consegui preparar a voz: %s", exc)

    async def wav(self, texto: str) -> bytes:
        """O WAV da frase. Levanta `VozIndisponivel` se não houver como."""
        texto = " ".join(texto.split())[:TEXTO_MAX]
        if not texto:
            raise ValueError("texto vazio")
        if self._erro:
            # Falhou uma vez ao carregar: não tenta de novo a cada frase, que
            # seria um download ou um import falhando em todo turno.
            raise VozIndisponivel(self._erro)
        if texto in self._cache:
            self._cache.move_to_end(texto)
            return self._cache[texto]
        async with self._fila:
            # Quem refez o pedido esperou aqui enquanto o primeiro sintetizava.
            if texto in self._cache:
                return self._cache[texto]
            inicio = time.perf_counter()
            try:
                audio = await asyncio.to_thread(self._sintetizar, texto)
            except VozIndisponivel as exc:
                self._erro = str(exc)
                log.warning("voz do servidor desligada: %s", exc)
                raise
        log.info("voz: %d letras em %.2fs", len(texto), time.perf_counter() - inicio)
        self._cache[texto] = audio
        while len(self._cache) > CACHE_MAX:
            self._cache.popitem(last=False)
        return audio
