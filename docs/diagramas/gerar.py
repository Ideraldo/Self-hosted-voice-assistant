"""Desenha os diagramas de arquitetura que usam icones, e grava em docs/img/.

    python docs/diagramas/gerar.py

Por que um script e nao Mermaid: o Mermaid do GitHub so desenha caixas, e um
diagrama de arquitetura se le mais rapido quando o Docker parece o Docker e o
Spotify parece o Spotify. Por que um script e nao uma ferramenta de desenho: o
resultado e um SVG de texto, que cabe num diff, e mudar um rotulo e mudar uma
linha aqui. So usa a biblioteca padrao.

Os icones em `icones/` vem de dois conjuntos abertos: os `marca-*.svg` sao do
Simple Icons (CC0), os demais do Lucide (licenca ISC). As marcas continuam
sendo de quem sao; aqui elas so identificam o servico. Por isso logotipo so
entra em cima do proprio produto: o que e codigo deste repositorio, ou ainda
nao tem fornecedor escolhido (o LLM de nuvem), leva icone neutro do Lucide.

Como o arquivo se organiza: os ajudantes de desenho primeiro, depois uma funcao
por figura com os textos dela logo acima, e `FIGURAS` no fim dizendo o que
`main` grava. Cada figura sai em portugues e em ingles.

Nao ha medicao de texto: quem escreve um rotulo e quem garante que ele cabe.
A conta de bolso e 6,4 px por caractere no corpo 12 e 8,5 px no titulo de
cartao (corpo 15, peso 600). Mudou um texto, rode o script e olhe o SVG.

A convencao de cores e tracos e a mesma em todas as figuras:

- seta preta: chamada local, ou HTTP comum;
- seta azul grossa: o que cruza a rede entre o aparelho e o gateway;
- roxo: o que fala Model Context Protocol;
- tracejado: opcional; existe no codigo e nao esta em uso.
"""

from __future__ import annotations

import re
from pathlib import Path
from xml.sax.saxutils import escape

AQUI = Path(__file__).resolve().parent
ICONES = AQUI / "icones"
SAIDA = AQUI.parent / "img"

FONTE = "-apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
TINTA = "#1f2328"
CINZA = "#59636e"
BORDA = "#d1d9e0"
ZONA = "#f6f8fa"
REDE = "#0969da"       # o que cruza a rede
MCP = "#8250df"        # o que fala Model Context Protocol
LOCAL = "#1f2328"      # o que nunca sai do aparelho

MARCAS = {
    "raspberrypi": "#A22846",
    "docker": "#2496ED",
    "fastapi": "#009688",
    "ollama": "#1f2328",
    "spotify": "#1DB954",
    "duckduckgo": "#DE5833",
    "modelcontextprotocol": "#8250df",
    "python": "#3776AB",
    "sqlite": "#003B57",
}

# Altura de um cartao e a metade dela: quase toda seta sai do meio de um lado.
H = 74
M = H // 2


# --------------------------------------------------------------------------
# Ajudantes de desenho
# --------------------------------------------------------------------------


def icone(nome: str, x: float, y: float, lado: float, cor: str = TINTA) -> str:
    """O miolo de um SVG de `icones/`, reposicionado e colorido."""
    marca = nome in MARCAS
    bruto = (ICONES / (f"marca-{nome}.svg" if marca else f"{nome}.svg")).read_text(encoding="utf-8")
    miolo = re.search(r"<svg[^>]*>(.*)</svg>", bruto, flags=re.S).group(1)
    miolo = re.sub(r"<title>.*?</title>", "", miolo, flags=re.S).strip()
    # Alguns icones do Lucide preenchem um ponto com `currentColor`, que num
    # SVG embutido como <img> e sempre preto: troca pela cor pedida.
    miolo = miolo.replace("currentColor", cor)
    escala = lado / 24
    pintura = (
        f'fill="{MARCAS[nome]}"'
        if marca
        else f'fill="none" stroke="{cor}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"'
    )
    return f'<g transform="translate({x},{y}) scale({escala})" {pintura}>{miolo}</g>'


def texto(x, y, s, tam=13, cor=TINTA, peso=400, ancora="start") -> str:
    return (
        f'<text x="{x}" y="{y}" font-size="{tam}" fill="{cor}" font-weight="{peso}" '
        f'text-anchor="{ancora}">{escape(s)}</text>'
    )


def abrir(L, A, alt) -> list[str]:
    """O comeco de toda figura: as pontas de seta e a tela branca arredondada.

    A tela e branca de proposito, e nao transparente: o GitHub mostra o <img>
    em cima da pagina, que no tema escuro e quase preta, e texto escuro sem
    fundo proprio sumiria.
    """
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {L} {A}" width="{L}" height="{A}" '
        f'font-family="{FONTE}" role="img" aria-label="{escape(alt)}">',
        "<defs>",
        f'<marker id="ponta-local" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{LOCAL}"/></marker>',
        f'<marker id="ponta-rede" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{REDE}"/></marker>',
        f'<marker id="ponta-mcp" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{MCP}"/></marker>',
        "</defs>",
        f'<rect x="0.75" y="0.75" width="{L - 1.5}" height="{A - 1.5}" rx="16" fill="#ffffff" stroke="{BORDA}" stroke-width="1.5"/>',
    ]


def cartao(x, y, w, nome_icone, titulo, sub, h=H, tracejado=False) -> str:
    traco = ' stroke-dasharray="6 4"' if tracejado else ""
    return "".join(
        [
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="#ffffff" stroke="{CINZA if tracejado else BORDA}" stroke-width="1.5"{traco}/>',
            f'<rect x="{x + 14}" y="{y + 17}" width="40" height="40" rx="9" fill="{ZONA}" stroke="{BORDA}"/>',
            icone(nome_icone, x + 22, y + 25, 24),
            texto(x + 66, y + 33, titulo, 15, peso=600),
            texto(x + 66, y + 52, sub, 12, CINZA),
        ]
    )


def zona(x, y, w, h, nome_icone, titulo, sub, tracejada=False) -> str:
    borda = f'stroke="{CINZA}" stroke-width="1.5" stroke-dasharray="6 4"' if tracejada else f'stroke="{BORDA}" stroke-width="1.5"'
    return "".join(
        [
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{ZONA}" {borda}/>',
            icone(nome_icone, x + 20, y + 17, 22),
            texto(x + 52, y + 27, titulo, 16, peso=700),
            texto(x + 52, y + 45, sub, 12, CINZA),
        ]
    )


def seta(pontos, cor=LOCAL, grossura=1.75, tracejada=False, dupla=False) -> str:
    """Linha em cotovelos, com cantos arredondados e ponta no fim.

    `dupla` poe ponta tambem no comeco: leitura e escrita no mesmo fio.
    """
    r = 8
    d = f"M{pontos[0][0]},{pontos[0][1]}"
    for i in range(1, len(pontos) - 1):
        (x0, y0), (x1, y1), (x2, y2) = pontos[i - 1], pontos[i], pontos[i + 1]
        ax = x1 - r * ((x1 > x0) - (x1 < x0)); ay = y1 - r * ((y1 > y0) - (y1 < y0))
        bx = x1 + r * ((x2 > x1) - (x2 < x1)); by = y1 + r * ((y2 > y1) - (y2 < y1))
        d += f" L{ax},{ay} Q{x1},{y1} {bx},{by}"
    d += f" L{pontos[-1][0]},{pontos[-1][1]}"
    ponta = {REDE: "rede", MCP: "mcp"}.get(cor, "local")
    traco = ' stroke-dasharray="6 4"' if tracejada else ""
    comeco = f' marker-start="url(#ponta-{ponta})"' if dupla else ""
    return f'<path d="{d}" fill="none" stroke="{cor}" stroke-width="{grossura}"{traco}{comeco} marker-end="url(#ponta-{ponta})"/>'


def rotulo(x, y, s, cor=CINZA, ancora="middle") -> str:
    largura = len(s) * 6.4 + 14
    x0 = x - largura / 2 if ancora == "middle" else x - 7
    return (
        f'<rect x="{x0}" y="{y - 14}" width="{largura}" height="20" rx="6" fill="#ffffff"/>'
        + texto(x if ancora == "middle" else x, y, s, 12, cor, 500, ancora)
    )


def circulo(x, y, nome_icone, legenda) -> str:
    return "".join(
        [
            f'<circle cx="{x}" cy="{y}" r="26" fill="#ffffff" stroke="{BORDA}" stroke-width="1.5"/>',
            icone(nome_icone, x - 12, y - 12, 24),
            texto(x, y + 46, legenda, 12, CINZA, 500, "middle"),
        ]
    )


def selo(x, y, w, nome_icone, s, cor, fundo) -> str:
    """Etiqueta pequena montada na borda de um cartao, onde o olho bate primeiro."""
    return "\n".join(
        [
            f'<rect x="{x}" y="{y}" width="{w}" height="24" rx="12" fill="{fundo}" stroke="{cor}" stroke-width="1.5"/>',
            icone(nome_icone, x + 9, y + 5.5, 13, cor),
            texto(x + 27, y + 16.5, s, 12, cor, 700),
        ]
    )


def pilula_ws(cx, cy, linha1, linha2) -> str:
    """A pilula do WebSocket. Vai por cima das duas setas azuis, no vao entre os processos."""
    return "\n".join(
        [
            f'<rect x="{cx - 55}" y="{cy - 26}" width="110" height="52" rx="26" fill="#ddf4ff" stroke="{REDE}" stroke-width="1.5"/>',
            texto(cx, cy - 4, linha1, 13, REDE, 700, "middle"),
            texto(cx, cy + 13, linha2, 11.5, REDE, 500, "middle"),
        ]
    )


def linhas(x, y, textos, cor=CINZA, ancora="middle", passo=16, peso=500) -> str:
    """Varias linhas de texto pequeno, uma embaixo da outra."""
    return "".join(texto(x, y + i * passo, s, 12, cor, peso, ancora) for i, s in enumerate(textos))


def legenda(x, y, cor, grossura, tracejada, s) -> str:
    """Uma entrada de legenda: a amostra do traco e o que ele quer dizer."""
    return seta([(x, y - 4), (x + 34, y - 4)], cor, grossura, tracejada) + texto(x + 44, y, s, 12, CINZA, 500)


# --------------------------------------------------------------------------
# Figura 1: alto nivel
# --------------------------------------------------------------------------

ALTO_NIVEL = {
    "pt": {
        "alt": "Arquitetura do Ideraldinho em alto nível",
        "voz": "Voz",
        "som": "Alto-falante",
        "caixinha": "Caixinha",
        "caixinha_sub": "em casa · ESP32-S3 com tela",
        "gateway": "Gateway",
        "gateway_sub": "numa VPS · guarda os segredos",
        "ouvir": ("Ouvir", "nome · fim da fala"),
        "agenda": ("Timer e alarme", "tocam sem internet"),
        "rosto": ("Rosto", "olhos e boca na tela"),
        "falar": ("Falar", "toca enquanto baixa"),
        "stt": ("Transcrição", "faster-whisper"),
        "sessao": ("Sessão", "conversa · ferramentas"),
        "ferramentas": ("Ferramentas", "o código executa"),
        "tts": ("Voz", "Piper · voz própria"),
        "celular": ("Celular ou navegador", "a página /app"),
        "sobe_voz": "sua voz sobe, o texto volta",
        "desce_voz": "a frase sobe, a voz volta",
        "ws": ("WebSocket", "só texto"),
        "mesmos": "os mesmos três endereços",
        "fora": "Serviços externos",
        "llm": ("Claude Haiku", "API da Anthropic"),
        "spotify": ("Spotify", "toca na Echo ou no PC"),
        "financas": ("App de finanças", "consulta e lança gasto"),
        "tempo": ("Previsão do tempo", "Open-Meteo"),
        "busca": ("Busca na internet", "DuckDuckGo · Brave"),
    },
    "en": {
        "alt": "Ideraldinho high-level architecture",
        "voz": "Voice",
        "som": "Speaker",
        "caixinha": "Desk box",
        "caixinha_sub": "at home · ESP32-S3 with a screen",
        "gateway": "Gateway",
        "gateway_sub": "on a VPS · holds the secrets",
        "ouvir": ("Listen", "wake word · end of speech"),
        "agenda": ("Timers and alarms", "ring with no internet"),
        "rosto": ("Face", "eyes and mouth on screen"),
        "falar": ("Speak", "plays while it downloads"),
        "stt": ("Speech to text", "faster-whisper"),
        "sessao": ("Session", "conversation · tool loop"),
        "ferramentas": ("Tools", "run by code, not the LLM"),
        "tts": ("Text to speech", "Piper · the owner's voice"),
        "celular": ("Phone or browser", "the /app page"),
        "sobe_voz": "your voice goes up, text comes back",
        "desce_voz": "a sentence goes up, voice comes back",
        "ws": ("WebSocket", "text only"),
        "mesmos": "the same three endpoints",
        "fora": "External services",
        "llm": ("Claude Haiku", "Anthropic API"),
        "spotify": ("Spotify", "plays on an Echo or a PC"),
        "financas": ("Finance app", "queries, logs expenses"),
        "tempo": ("Weather", "Open-Meteo"),
        "busca": ("Web search", "DuckDuckGo · Brave"),
    },
}


def alto_nivel(lingua: str) -> str:
    t = ALTO_NIVEL[lingua]
    # Cada linha da caixinha encara, na mesma altura, a parte do gateway com que
    # ela fala: assim os tres fios azuis saem retos e se leem de cima para baixo.
    w, wx = 245, 245
    ca, cb, cx = 170, 740, 1100
    r1, r2, r3, r4 = 100, 210, 320, 430
    e = [80, 186, 272, 358, 444]
    fundo, r5 = 525, 555
    L, A = cx + wx + 20, r5 + H + 25
    vao = (ca + w + cb) / 2
    p = [
        *abrir(L, A, t["alt"]),
        zona(150, 30, w + 40, fundo - 30, "cpu", t["caixinha"], t["caixinha_sub"]),
        zona(cb - 20, 30, w + 40, fundo - 30, "docker", t["gateway"], t["gateway_sub"]),
        texto(cx + wx / 2, 57, t["fora"], 12, CINZA, 600, "middle"),
        # os tres fios que cruzam a rede
        seta([(ca + w, r1 + M), (cb, r1 + M)], REDE, 2.5, dupla=True),
        rotulo(vao, r1 + M - 14, t["sobe_voz"], REDE),
        seta([(ca + w, r2 + M), (cb, r2 + M)], REDE, 2.5, dupla=True),
        pilula_ws(vao, r2 + M, *t["ws"]),
        seta([(ca + w, r4 + M), (cb, r4 + M)], REDE, 2.5, dupla=True),
        rotulo(vao, r4 + M - 14, t["desce_voz"], REDE),
        # a caixinha
        cartao(ca, r1, w, "mic", *t["ouvir"]),
        cartao(ca, r2, w, "alarm-clock", *t["agenda"]),
        cartao(ca, r3, w, "smile", *t["rosto"]),
        cartao(ca, r4, w, "volume-2", *t["falar"]),
        # o gateway
        cartao(cb, r1, w, "captions", *t["stt"]),
        cartao(cb, r2, w, "messages-square", *t["sessao"]),
        cartao(cb, r3, w, "wrench", *t["ferramentas"]),
        cartao(cb, r4, w, "audio-lines", *t["tts"]),
        seta([(cb + 122, r2 + H), (cb + 122, r3)]),
        # o segundo cliente
        cartao(ca, r5, w, "app-window", *t["celular"]),
        seta([(ca + w, r5 + M), (cb + 122, r5 + M), (cb + 122, fundo)], REDE, 2.5, dupla=True),
        rotulo(vao, r5 + M + 4, t["mesmos"], REDE),
        # fora
        cartao(cx, e[0], wx, "cloud-cog", *t["llm"]),
        cartao(cx, e[1], wx, "spotify", *t["spotify"]),
        cartao(cx, e[2], wx, "wallet", *t["financas"]),
        cartao(cx, e[3], wx, "cloud", *t["tempo"]),
        cartao(cx, e[4], wx, "duckduckgo", *t["busca"]),
        selo(cx + wx - 78, e[2] - 10, 66, "modelcontextprotocol", "MCP", MCP, "#fbefff"),
        seta([(cb + w, r2 + 20), (1040, r2 + 20), (1040, e[0] + M), (cx, e[0] + M)]),
        seta([(cb + w, r3 + 15), (1040, r3 + 15), (1040, e[1] + M + 12), (cx, e[1] + M + 12)]),
        seta([(cb + w, r3 + 29), (1065, r3 + 29), (1065, e[2] + M), (cx, e[2] + M)], MCP, 2.25),
        seta([(cb + w, r3 + 44), (1065, r3 + 44), (1065, e[3] + M), (cx, e[3] + M)]),
        seta([(cb + w, r3 + 59), (1040, r3 + 59), (1040, e[4] + M), (cx, e[4] + M)]),
        # entrada e saida
        circulo(70, r1 + M, "user", t["voz"]),
        circulo(70, r4 + M, "speaker", t["som"]),
        seta([(96, r1 + M), (ca, r1 + M)]),
        seta([(ca, r4 + M), (96, r4 + M)]),
        "</svg>",
    ]
    return "\n".join(p) + "\n"


# --------------------------------------------------------------------------
# Figura 1b: o firmware da caixinha, modulo por modulo
# --------------------------------------------------------------------------

# O subtitulo de cada cartao e o arquivo, relativo a `firmware/main/`.
CAIXINHA = {
    "pt": {
        "alt": "Os módulos do firmware da caixinha e como se ligam",
        "zona": "Caixinha · ESP32-S3",
        "zona_sub": "C com ESP-IDF · caminhos relativos a firmware/main/",
        "voz": "Voz",
        "som": "Alto-falante",
        "mic": ("Microfones", "som.c"),
        "nome": ("“Ideraldinho”", "chamado.c"),
        "fim": ("Fim da fala", "fala.c"),
        "ciclo": ("Ciclo do turno", "assistente.c"),
        "rosto": ("Rosto", "rosto.c · tela.c"),
        "agenda": ("Timer e alarme", "tarefas.c · agenda.c"),
        "flash": ("Memória", "volume · Wi-Fi · agenda"),
        "voz_baixa": ("Voz da resposta", "voz.c · wav.c"),
        "saida": ("Alto-falante", "som.c"),
        "nuvem": ("Tudo que sai", "nuvem.c · adpcm.c"),
        "ota": ("Atualização", "atualizar.c"),
        "energia": ("Bateria e botões", "energia.c · app_main.c"),
        "portal": ("Primeira vez", "portal.c · rede.c"),
        "gateway": ("Gateway", "/stt · /ws · /tts"),
        "github": ("GitHub", "release caixinha"),
        "toque": "ou um toque na tela",
        "estado": "estado",
        "pedido": "tool_call",
        "fio": ["uma conexão HTTPS", "e um WebSocket"],
        "baixa": "binário novo",
        "toca": "toca sozinho",
    },
    "en": {
        "alt": "The modules of the desk box firmware and how they connect",
        "zona": "Desk box · ESP32-S3",
        "zona_sub": "C on ESP-IDF · paths relative to firmware/main/",
        "voz": "Voice",
        "som": "Speaker",
        "mic": ("Microphones", "som.c"),
        "nome": ("“Ideraldinho”", "chamado.c"),
        "fim": ("End of speech", "fala.c"),
        "ciclo": ("Turn loop", "assistente.c"),
        "rosto": ("Face", "rosto.c · tela.c"),
        "agenda": ("Timers and alarms", "tarefas.c · agenda.c"),
        "flash": ("Flash", "volume · Wi-Fi · schedule"),
        "voz_baixa": ("Reply voice", "voz.c · wav.c"),
        "saida": ("Speaker", "som.c"),
        "nuvem": ("The way out", "nuvem.c · adpcm.c"),
        "ota": ("Self-update", "atualizar.c"),
        "energia": ("Battery and buttons", "energia.c · app_main.c"),
        "portal": ("First setup", "portal.c · rede.c"),
        "gateway": ("Gateway", "/stt · /ws · /tts"),
        "github": ("GitHub", "caixinha release"),
        "toque": "or a tap on the screen",
        "estado": "state",
        "pedido": "tool_call",
        "fio": ["one HTTPS connection", "and one WebSocket"],
        "baixa": "new binary",
        "toca": "rings on its own",
    },
}


def caixinha(lingua: str) -> str:
    t = CAIXINHA[lingua]
    w = 240
    c1, c2, c3 = 140, 440, 740
    r1, r2, r3, r4, r5 = 130, 255, 380, 505, 630
    zx, zw = 120, 880
    gx, gw = 1170, 225
    L, A = gx + gw + 20, r5 + H + 50
    meio = (zx + zw + gx) / 2
    p = [
        *abrir(L, A, t["alt"]),
        zona(zx, 30, zw, A - 60, "cpu", t["zona"], t["zona_sub"]),
        # ouvir: o nome abre o microfone, ou o toque pula esse passo
        seta([(c1 + 120, r1), (c1 + 120, 104), (c3 + 120, 104), (c3 + 120, r1)]),
        rotulo(c2 + 120, 108, t["toque"]),
        cartao(c1, r1, w, "mic", *t["mic"]),
        cartao(c2, r1, w, "ear", *t["nome"]),
        cartao(c3, r1, w, "audio-lines", *t["fim"]),
        seta([(c1 + w, r1 + M), (c2, r1 + M)]),
        seta([(c2 + w, r1 + M), (c3, r1 + M)]),
        # o turno
        cartao(c2, r2, w, "smile", *t["rosto"]),
        cartao(c3, r2, w, "workflow", *t["ciclo"]),
        seta([(c3 + 120, r1 + H), (c3 + 120, r2)]),
        seta([(c3, r2 + M), (c2 + w, r2 + M)]),
        texto((c2 + w + c3) / 2, r2 + M - 8, t["estado"], 12, CINZA, 500, "middle"),
        # a agenda e so da placa: o gateway pede, ela guarda e toca
        cartao(c1, r3, w, "hard-drive", *t["flash"]),
        cartao(c2, r3, w, "alarm-clock", *t["agenda"]),
        cartao(c3, r3, w, "plug", *t["nuvem"]),
        seta([(c2, r3 + M), (c1 + w, r3 + M)], dupla=True),
        seta([(c3 + 120, r2 + H), (c3 + 120, r3)], dupla=True),
        seta([(c3, r3 + M), (c2 + w, r3 + M)]),
        texto((c2 + w + c3) / 2, r3 + M - 8, t["pedido"], 12, CINZA, 500, "middle"),
        # falar
        cartao(c1, r4, w, "volume-2", *t["saida"]),
        cartao(c3, r4, w, "captions", *t["voz_baixa"]),
        seta([(c3 + 120, r3 + H), (c3 + 120, r4)]),
        seta([(c3, r4 + 45), (c1 + w, r4 + 45)]),
        seta([(c2 + 120, r3 + H), (c2 + 120, r4 + 20), (c1 + w, r4 + 20)]),
        texto(c2 + 132, r3 + H + 30, t["toca"], 12, CINZA, 500),
        # o que cuida do proprio aparelho
        cartao(c1, r5, w, "wrench", *t["energia"]),
        cartao(c2, r5, w, "key-round", *t["portal"]),
        cartao(c3, r5, w, "history", *t["ota"]),
        # fora
        seta([(c3 + w, r3 + M), (gx, r3 + M)], REDE, 2.5, dupla=True),
        linhas(meio, r3 - 6, t["fio"], REDE),
        cartao(gx, r3, gw, "server", *t["gateway"]),
        cartao(gx, r5, gw, "cloud", *t["github"]),
        seta([(gx, r5 + M), (c3 + w, r5 + M)]),
        texto(meio, r5 + M - 9, t["baixa"], 12, CINZA, 500, "middle"),
        # entrada e saida
        circulo(60, r1 + M, "user", t["voz"]),
        circulo(60, r4 + M, "speaker", t["som"]),
        seta([(86, r1 + M), (c1, r1 + M)]),
        seta([(c1, r4 + M), (86, r4 + M)]),
        "</svg>",
    ]
    return "\n".join(p) + "\n"


# --------------------------------------------------------------------------
# Figura 2: o processo do dispositivo, modulo por modulo
# --------------------------------------------------------------------------

# O subtitulo de cada cartao e o caminho do arquivo, relativo a `device/`.
DISPOSITIVO = {
    "pt": {
        "alt": "Os módulos do processo do dispositivo e como se ligam",
        "zona": "Processo 1 · dispositivo",
        "zona_sub": "python -m device.main · caminhos relativos a device/ · tudo aqui funciona sem rede",
        "voz": "Voz",
        "som": "Alto-falante",
        "mic": ("Microfone + VAD", "audio/capture.py"),
        "wake": ("Wake word", "activation/wake.py"),
        "stt": ("STT faster-whisper", "stt/faster_whisper.py"),
        "roteador": ("Roteador nível 0", "router/intents.py"),
        "servicos": ("Serviços locais", "local/service.py"),
        "sqlite": ("SQLite", "local/store.py"),
        "agendador": ("Agendador", "local/scheduler.py"),
        "cliente": ("GatewayClient", "ws_client.py"),
        "tts": ("TTS Piper", "tts/piper_voice.py"),
        "saida": ("Alto-falante", "audio/playback.py"),
        "estados": ("Máquina de estados", "state.py"),
        "rosto": ("Servidor do rosto", "rosto/server.py"),
        "pagina": ("Rosto", "no navegador"),
        "gateway": ("Gateway", "api/session.py"),
        "gateway_nota": "o outro processo",
        "atalho": "sem wake word (o padrão), ou por 8 s depois de uma pergunta",
        "casou": "casou",
        "nao_casou": "não casou",
        "venceu": "venceu",
        "frase": "frase a falar",
        "frases": "frases da resposta",
        "ws_local": "WebSocket local · state + emotion",
        "ws": ("WebSocket", "só texto"),
        "sobe": ["session_start", "utterance · tool_result"],
        "desce": ["state · transcript", "tool_call · error"],
    },
    "en": {
        "alt": "The modules of the device process and how they connect",
        "zona": "Process 1 · device",
        "zona_sub": "python -m device.main · paths relative to device/ · all of it works with no network",
        "voz": "Voice",
        "som": "Speaker",
        "mic": ("Microphone + VAD", "audio/capture.py"),
        "wake": ("Wake word", "activation/wake.py"),
        "stt": ("STT faster-whisper", "stt/faster_whisper.py"),
        "roteador": ("Level-0 router", "router/intents.py"),
        "servicos": ("Local services", "local/service.py"),
        "sqlite": ("SQLite", "local/store.py"),
        "agendador": ("Scheduler", "local/scheduler.py"),
        "cliente": ("GatewayClient", "ws_client.py"),
        "tts": ("TTS Piper", "tts/piper_voice.py"),
        "saida": ("Speaker", "audio/playback.py"),
        "estados": ("State machine", "state.py"),
        "rosto": ("Face server", "rosto/server.py"),
        "pagina": ("Face", "in the browser"),
        "gateway": ("Gateway", "api/session.py"),
        "gateway_nota": "the other process",
        "atalho": "no wake word (the default), or for 8 s after a question",
        "casou": "match",
        "nao_casou": "no match",
        "venceu": "due",
        "frase": "sentence to speak",
        "frases": "reply sentences",
        "ws_local": "local WebSocket · state + emotion",
        "ws": ("WebSocket", "text only"),
        "sobe": ["session_start", "utterance · tool_result"],
        "desce": ["state · transcript", "tool_call · error"],
    },
}


def dispositivo(lingua: str) -> str:
    t = DISPOSITIVO[lingua]
    # Uma grade de 3 colunas por 5 linhas dentro da zona. O vao de 60 px entre
    # colunas e o que deixa uma seta horizontal ter ponta e um rotulo curto.
    w = 225
    c1, c2, c3 = 140, 425, 710
    r1, r2, r3, r4, r5 = 130, 255, 380, 505, 630
    zx, zw = 120, 835                    # a zona vai de 120 a 955
    gx, gw = 1125, 165                   # a coluna de fora: gateway e navegador
    L, A = gx + gw + 20, r5 + H + 50
    meio = (zx + zw + gx) / 2            # o vao onde mora a pilula
    p = [
        *abrir(L, A, t["alt"]),
        zona(zx, 30, zw, A - 60, "python", t["zona"], t["zona_sub"]),
        # o WebSocket: as duas setas azuis sao o unico fio para fora do processo
        seta([(c3 + w, r3 + 25), (gx, r3 + 25)], REDE, 2.5),
        seta([(gx, r3 + 50), (c3 + w, r3 + 50)], REDE, 2.5),
        pilula_ws(meio, r3 + M, *t["ws"]),
        linhas(meio, r3 - 15, t["sobe"], REDE),
        linhas(meio, r3 + 82, t["desce"], REDE),
        # o atalho por cima do wake word: e o caminho padrao (WAKE_ENABLED=0) e
        # tambem a janela de continuacao, que reabre o microfone sem o nome
        seta([(c1 + 112, r1), (c1 + 112, 104), (c3 + 112, 104), (c3 + 112, r1)]),
        rotulo((c1 + c3) / 2 + 112, 108, t["atalho"]),
        # linha 1: ouvir
        cartao(c1, r1, w, "mic", *t["mic"]),
        cartao(c2, r1, w, "ear", *t["wake"]),
        cartao(c3, r1, w, "captions", *t["stt"]),
        seta([(c1 + w, r1 + M), (c2, r1 + M)]),
        seta([(c2 + w, r1 + M), (c3, r1 + M)]),
        # linha 2: decidir, e resolver em casa o que der
        cartao(c1, r2, w, "sqlite", *t["sqlite"]),
        cartao(c2, r2, w, "alarm-clock", *t["servicos"]),
        cartao(c3, r2, w, "split", *t["roteador"]),
        seta([(c3 + 112, r1 + H), (c3 + 112, r2)]),
        seta([(c3, r2 + 25), (c2 + w, r2 + 25)]),
        texto(c3 - 30, r2 + 17, t["casou"], 12, CINZA, 500, "middle"),
        seta([(c2, r2 + M), (c1 + w, r2 + M)], dupla=True),
        # linha 3: o agendador e a porta para o gateway
        cartao(c1, r3, w, "calendar-clock", *t["agendador"]),
        cartao(c3, r3, w, "plug", *t["cliente"]),
        seta([(c1 + 112, r2 + H), (c1 + 112, r3)], dupla=True),
        seta([(c3 + 112, r2 + H), (c3 + 112, r3)]),
        texto(c3 + 124, r2 + H + 30, t["nao_casou"], 12, CINZA, 500),
        # o tool_call volta pelo mesmo fio e termina no mesmo codigo do regex (D18)
        seta([(c3, r3 + M), (c3 - 30, r3 + M), (c3 - 30, r2 + 52), (c2 + w, r2 + 52)]),
        texto(c3 - 40, r2 + H + 30, "tool_call", 12, CINZA, 500, "end"),
        # linha 4: falar. Tres origens, um Piper so.
        cartao(c1, r4, w, "volume-2", *t["saida"]),
        cartao(c2, r4, w, "audio-lines", *t["tts"]),
        seta([(c1 + w, r3 + M), (c2 + 50, r3 + M), (c2 + 50, r4)]),
        texto(c1 + w + 30, r3 + M - 8, t["venceu"], 12, CINZA, 500, "middle"),
        seta([(c2 + 130, r2 + H), (c2 + 130, r4)]),
        texto(c2 + 142, r3 + M + 4, t["frase"], 12, CINZA, 500),
        seta([(c3 + 112, r3 + H), (c3 + 112, r4 + M), (c2 + w, r4 + M)]),
        rotulo(c2 + w + 97, r4 + M + 4, t["frases"]),
        seta([(c2, r4 + M), (c1 + w, r4 + M)]),
        # linha 5: o rosto assina a maquina de estados; nao esta no caminho do turno
        cartao(c1, r5, w, "workflow", *t["estados"]),
        cartao(c2, r5, w, "smile", *t["rosto"]),
        seta([(c1 + w, r5 + M), (c2, r5 + M)]),
        seta([(c2 + w, r5 + M), (gx, r5 + M)]),
        rotulo(c3 + 112, r5 + M + 4, t["ws_local"]),
        # fora do processo
        cartao(gx, r3, gw, "fastapi", *t["gateway"]),
        texto(gx + gw / 2, r3 + H + 20, t["gateway_nota"], 12, CINZA, 500, "middle"),
        cartao(gx, r5, gw, "app-window", *t["pagina"]),
        # entrada e saida
        circulo(60, r1 + M, "user", t["voz"]),
        circulo(60, r4 + M, "volume-2", t["som"]),
        seta([(86, r1 + M), (c1, r1 + M)]),
        seta([(c1, r4 + M), (86, r4 + M)]),
        "</svg>",
    ]
    return "\n".join(p) + "\n"


# --------------------------------------------------------------------------
# Figura 3: o processo do gateway, modulo por modulo
# --------------------------------------------------------------------------

# O subtitulo de cada cartao e o caminho do arquivo, relativo a `gateway/`.
GATEWAY = {
    "pt": {
        "alt": "Os módulos do processo do gateway e os serviços que ele alcança",
        "zona": "Gateway",
        "zona_sub": "uvicorn gateway.main:app · caminhos relativos a gateway/ · os segredos moram aqui",
        "aparelho": "Aparelho",
        "ws": ("/ws", "só texto"),
        "sobe": ["session_start", "utterance · tool_result"],
        "desce": ["state · transcript", "tool_call · error"],
        "audio": "só caixinha e página",
        "conversa": ("Conversation", "conversation/history.py"),
        "sessao": ("Session", "api/session.py"),
        "tempos": ("Tempos do turno", "timing.py"),
        "agenda": ("Agenda: só declara", "caixinha_ · device_tools"),
        "stt": ("Transcrição", "stt/ouvido.py"),
        "tts": ("Voz", "tts/voz.py"),
        "dinheiro": ("Dinheiro falado", "tools/dinheiro.py"),
        "anthropic": ("Cliente Anthropic", "llm/anthropic.py"),
        "provedor": ("LLM + reserva", "llm/base.py · fallback.py"),
        "outros": ("Outros clientes", "openai_compat · ollama"),
        "musica": ("Música", "tools/spotify.py"),
        "busca": ("Busca", "tools/search.py"),
        "clima": ("Tempo e relógio", "tools/clima.py"),
        "financas": ("Finanças", "financas.py · lancar.py"),
        "token": "gateway/data/",
        "fora": "Fora do processo",
        "x_claude": ("Claude Haiku", "o que está no ar"),
        "x_outros": ("OpenAI, Ollama…", "trocar é configuração"),
        "x_spotify": ("Spotify", "Web API"),
        "x_busca": ("Busca na internet", "DuckDuckGo · Brave"),
        "x_clima": ("Open-Meteo", "sem chave"),
        "x_financas": ("App de finanças", "servidor MCP"),
        "leg_rede": "cruza a rede",
        "leg_opcao": "opcional",
        "leg_mcp": "MCP",
    },
    "en": {
        "alt": "The modules of the gateway process and the services it reaches",
        "zona": "Gateway",
        "zona_sub": "uvicorn gateway.main:app · paths relative to gateway/ · the secrets live here",
        "aparelho": "Client",
        "ws": ("/ws", "text only"),
        "sobe": ["session_start", "utterance · tool_result"],
        "desce": ["state · transcript", "tool_call · error"],
        "audio": "desk box and web page only",
        "conversa": ("Conversation", "conversation/history.py"),
        "sessao": ("Session", "api/session.py"),
        "tempos": ("Turn timings", "timing.py"),
        "agenda": ("Schedules: declared", "caixinha_ · device_tools"),
        "stt": ("Speech to text", "stt/ouvido.py"),
        "tts": ("Text to speech", "tts/voz.py"),
        "dinheiro": ("Spoken money", "tools/dinheiro.py"),
        "anthropic": ("Anthropic client", "llm/anthropic.py"),
        "provedor": ("LLM + fallback", "llm/base.py · fallback.py"),
        "outros": ("Other clients", "openai_compat · ollama"),
        "musica": ("Music", "tools/spotify.py"),
        "busca": ("Search", "tools/search.py"),
        "clima": ("Weather and clock", "tools/clima.py"),
        "financas": ("Finances", "financas.py · lancar.py"),
        "token": "gateway/data/",
        "fora": "Outside the process",
        "x_claude": ("Claude Haiku", "what is live today"),
        "x_outros": ("OpenAI, Ollama…", "swapping is configuration"),
        "x_spotify": ("Spotify", "Web API"),
        "x_busca": ("Web search", "DuckDuckGo · Brave"),
        "x_clima": ("Open-Meteo", "no key"),
        "x_financas": ("Finance app", "MCP server"),
        "leg_rede": "crosses the network",
        "leg_opcao": "optional",
        "leg_mcp": "MCP",
    },
}


def gateway(lingua: str) -> str:
    t = GATEWAY[lingua]
    # Duas colunas dentro da zona: a esquerda o que nao fala com ninguem de fora,
    # a direita o que fala -- e cada cartao da direita fica na mesma linha do
    # servico que alcanca, para a seta ser reta.
    w = 245
    ca, cb, cx = 290, 595, 945
    linha = [100 + 106 * i for i in range(7)]
    r1, r2, r3, r4, r5, r6, r7 = linha
    zx, zw = 270, 590
    tronco = (ca + w + cb) / 2           # o vao por onde descem as ferramentas
    L, A = cx + w + 20, r7 + H + 90
    ws = (86 + zx) / 2
    fora = (cb + w + 20 + cx) / 2 - 2
    p = [
        *abrir(L, A, t["alt"]),
        zona(zx, 30, zw, r7 + H - 5, "fastapi", t["zona"], t["zona_sub"]),
        texto(cx + w / 2, 57, t["fora"], 12, CINZA, 600, "middle"),
        # o WebSocket
        seta([(84, r2 + 25), (ca, r2 + 25)], REDE, 2.5),
        seta([(ca, r2 + 50), (84, r2 + 50)], REDE, 2.5),
        pilula_ws(ws, r2 + M, *t["ws"]),
        linhas(ws, r2 - 15, t["sobe"], REDE),
        linhas(ws, r2 + 82, t["desce"], REDE),
        circulo(60, r2 + M, "mic", t["aparelho"]),
        # o audio: dois pedidos HTTP, so de quem nao transcreve em casa
        seta([(60, r2 + M + 56), (60, r5 + M), (ca, r5 + M)], REDE, 2.5, dupla=True),
        seta([(60, r5 + M - 10), (60, r6 + M), (ca, r6 + M)], REDE, 2.5),
        rotulo(175, r5 + M + 4, "POST /stt", REDE),
        rotulo(175, r6 + M + 4, "POST /tts", REDE),
        texto(76, r5 + M + 56, t["audio"], 12, REDE, 500),
        # o que nao sai de casa
        cartao(ca, r1, w, "history", *t["conversa"]),
        cartao(ca, r2, w, "messages-square", *t["sessao"]),
        cartao(ca, r3, w, "timer", *t["tempos"]),
        cartao(ca, r4, w, "alarm-clock", *t["agenda"]),
        cartao(ca, r5, w, "captions", *t["stt"]),
        cartao(ca, r6, w, "audio-lines", *t["tts"]),
        cartao(ca, r7, w, "banknote", *t["dinheiro"]),
        seta([(ca + 122, r2), (ca + 122, r1 + H)]),
        seta([(ca + 122, r2 + H), (ca + 122, r3)]),
        # o LLM: um provedor, ou dois em fila quando ha reserva configurado
        cartao(cb, r1, w, "cloud-cog", *t["anthropic"]),
        cartao(cb, r2, w, "split", *t["provedor"]),
        cartao(cb, r3, w, "cpu", *t["outros"]),
        seta([(ca + w, r2 + 25), (cb, r2 + 25)]),
        seta([(cb + 122, r2), (cb + 122, r1 + H)]),
        seta([(cb + 122, r2 + H), (cb + 122, r3)], tracejada=True),
        # as ferramentas: um tronco que desce pelo vao
        cartao(cb, r4, w, "music", *t["musica"]),
        cartao(cb, r5, w, "search", *t["busca"]),
        cartao(cb, r6, w, "cloud", *t["clima"]),
        cartao(cb, r7, w, "wallet", *t["financas"]),
        seta([(ca + w, r2 + 52), (tronco, r2 + 52), (tronco, r4 + M), (ca + w, r4 + M)]),
        *[
            seta([(ca + w, r2 + 52), (tronco, r2 + 52), (tronco, r + M), (cb, r + M)])
            for r in (r4, r5, r6)
        ],
        seta([(ca + w, r2 + 52), (tronco, r2 + 52), (tronco, r7 + 22), (cb, r7 + 22)]),
        seta([(cb, r7 + 52), (ca + w, r7 + 52)]),
        # os tokens do Spotify e das financas moram em disco, do lado de ca (D21)
        selo(cb + w - 136, r4 - 12, 124, "key-round", t["token"], CINZA, "#ffffff"),
        selo(cb + w - 136, r7 - 12, 124, "key-round", t["token"], CINZA, "#ffffff"),
        # fora do processo
        cartao(cx, r1, w, "cloud", *t["x_claude"]),
        cartao(cx, r3, w, "cloud", *t["x_outros"], tracejado=True),
        cartao(cx, r4, w, "spotify", *t["x_spotify"]),
        cartao(cx, r5, w, "duckduckgo", *t["x_busca"]),
        cartao(cx, r6, w, "cloud", *t["x_clima"]),
        cartao(cx, r7, w, "wallet", *t["x_financas"]),
        selo(cx + w - 78, r7 - 12, 66, "modelcontextprotocol", "MCP", MCP, "#fbefff"),
        seta([(cb + w, r1 + M), (cx, r1 + M)]),
        seta([(cb + w, r3 + M), (cx, r3 + M)], tracejada=True),
        *[seta([(cb + w, r + M), (cx, r + M)]) for r in (r4, r5, r6)],
        seta([(cb + w, r7 + M), (cx, r7 + M)], MCP, 2.25),
        *[texto(fora, r + M - 8, "HTTPS", 12, CINZA, 500, "middle") for r in (r1, r4, r5, r6)],
        legenda(290, A - 24, REDE, 2.5, False, t["leg_rede"]),
        legenda(520, A - 24, LOCAL, 1.75, True, t["leg_opcao"]),
        legenda(690, A - 24, MCP, 2.25, False, t["leg_mcp"]),
        "</svg>",
    ]
    return "\n".join(p) + "\n"


# --------------------------------------------------------------------------
# Figura 4: implantacao
# --------------------------------------------------------------------------

IMPLANTACAO = {
    "pt": {
        "alt": "Implantação: a caixinha e o celular em casa, o gateway em contêiner numa VPS atrás de um proxy TLS",
        "casa": "Em casa",
        "casa_sub": "Wi-Fi de 2,4 GHz",
        "vps": "VPS",
        "vps_sub": "1 vCPU · 4 GB · docker compose",
        "caixinha": ("Caixinha", "ESP32-S3 · firmware/"),
        "celular": ("Celular", "navegador · /app"),
        "echo": ("Echo ou PC", "Spotify Connect"),
        "proxy": ("Caddy", "TLS · portas 80 e 443"),
        "gateway": ("Gateway", "sem porta publicada"),
        "volume": ("Volume gateway-data", "tokens · vozes · modelos"),
        "claude": ("Claude Haiku", "API da Anthropic"),
        "financas": ("App de finanças", "servidor MCP"),
        "internet": ("Tempo e busca", "Open-Meteo · DuckDuckGo"),
        "spotify": ("Spotify", "Web API"),
        "ws": ("HTTPS · WSS", "com token"),
        "musica": "a música sai aqui, e não na caixinha",
        "github": ("GitHub", "o CI publica o firmware"),
        "ota": "atualização pelo Wi-Fi",
    },
    "en": {
        "alt": "Deployment: the desk box and the phone at home, the gateway container on a VPS behind a TLS proxy",
        "casa": "At home",
        "casa_sub": "2.4 GHz Wi-Fi",
        "vps": "VPS",
        "vps_sub": "1 vCPU · 4 GB · docker compose",
        "caixinha": ("Desk box", "ESP32-S3 · firmware/"),
        "celular": ("Phone", "browser · /app"),
        "echo": ("Echo or PC", "Spotify Connect"),
        "proxy": ("Caddy", "TLS · ports 80 and 443"),
        "gateway": ("Gateway", "no published port"),
        "volume": ("gateway-data volume", "tokens · voices · models"),
        "claude": ("Claude Haiku", "Anthropic API"),
        "financas": ("Finance app", "MCP server"),
        "internet": ("Weather and search", "Open-Meteo · DuckDuckGo"),
        "spotify": ("Spotify", "Web API"),
        "ws": ("HTTPS · WSS", "with a token"),
        "musica": "music comes out here, not on the desk box",
        "github": ("GitHub", "CI publishes the firmware"),
        "ota": "over-the-air update",
    },
}


def implantacao(lingua: str) -> str:
    t = IMPLANTACAO[lingua]
    w = 245
    c1, c2, cx = 40, 480, 850
    r1, r2, r3 = 110, 235, 390
    e1, e2, e3, e4 = 70, 170, 270, 390
    fundo = r3 + H + 20
    r5 = fundo + 60
    L, A = cx + w + 20, r5 + H + 25
    vao = (c1 + w + 20 + c2 - 20) / 2
    p = [
        *abrir(L, A, t["alt"]),
        zona(20, 30, w + 40, fundo - 30, "monitor", t["casa"], t["casa_sub"]),
        zona(c2 - 20, 30, w + 40, fundo - 30, "server", t["vps"], t["vps_sub"]),
        # tudo que vem de casa entra pela mesma porta
        seta([(c1 + w, r1 + M), (c2, r1 + M)], REDE, 2.5, dupla=True),
        seta([(c1 + w, r2 + M), (c2 - 50, r2 + M), (c2 - 50, r1 + 56), (c2, r1 + 56)], REDE, 2.5, dupla=True),
        pilula_ws(vao, r1 + M, *t["ws"]),
        cartao(c1, r1, w, "cpu", *t["caixinha"]),
        cartao(c1, r2, w, "app-window", *t["celular"]),
        cartao(c1, r3, w, "speaker", *t["echo"]),
        cartao(c2, r1, w, "lock", *t["proxy"]),
        cartao(c2, r2, w, "docker", *t["gateway"]),
        cartao(c2, r3, w, "hard-drive", *t["volume"]),
        seta([(c2 + 122, r1 + H), (c2 + 122, r2)]),
        seta([(c2 + 122, r2 + H), (c2 + 122, r3)], dupla=True),
        # fora
        cartao(cx, e1, w, "cloud-cog", *t["claude"]),
        cartao(cx, e2, w, "wallet", *t["financas"]),
        cartao(cx, e3, w, "duckduckgo", *t["internet"]),
        cartao(cx, e4, w, "spotify", *t["spotify"]),
        selo(cx + w - 78, e2 - 12, 66, "modelcontextprotocol", "MCP", MCP, "#fbefff"),
        seta([(c2 + w, r2 + 15), (775, r2 + 15), (775, e1 + M), (cx, e1 + M)]),
        seta([(c2 + w, r2 + 29), (805, r2 + 29), (805, e2 + M), (cx, e2 + M)], MCP, 2.25),
        seta([(c2 + w, r2 + 44), (805, r2 + 44), (805, e3 + M), (cx, e3 + M)]),
        seta([(c2 + w, r2 + 59), (775, r2 + 59), (775, e4 + M), (cx, e4 + M)]),
        # o Spotify manda tocar no aparelho Connect, e nao na caixinha (D23)
        seta([(cx + 160, e4 + H), (cx + 160, fundo + 30), (c1 + 122, fundo + 30), (c1 + 122, r3 + H)]),
        rotulo(c2 + 122, fundo + 34, t["musica"]),
        # a caixinha se atualiza sozinha
        cartao(c2, r5, w, "cloud", *t["github"]),
        seta([(c2, r5 + M), (30, r5 + M), (30, r1 + M), (c1, r1 + M)]),
        rotulo(vao - 80, r5 + M + 4, t["ota"]),
        "</svg>",
    ]
    return "\n".join(p) + "\n"


# --------------------------------------------------------------------------

# Nome do arquivo (sem a lingua e a extensao) -> quem desenha.
FIGURAS = {
    "arquitetura-alto-nivel": alto_nivel,
    "arquitetura-caixinha": caixinha,
    "arquitetura-dispositivo": dispositivo,
    "arquitetura-gateway": gateway,
    "implantacao": implantacao,
}


def main() -> None:
    SAIDA.mkdir(exist_ok=True)
    for nome, desenhar in FIGURAS.items():
        for lingua in ("pt", "en"):
            destino = SAIDA / f"{nome}.{lingua}.svg"
            destino.write_text(desenhar(lingua), encoding="utf-8")
            print(destino.relative_to(AQUI.parent.parent))


if __name__ == "__main__":
    main()
