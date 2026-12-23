"""Ferramentas que o LLM pode chamar (plano, seção 3).

Sete grupos, e a primeira diferença entre eles é onde a execução acontece:

- **`device_tools`** — timer, alarme, agenda. O gateway declara e transporta; a
  execução é do dispositivo, sempre (plano, seção 5, regra 3). É o que faz o
  despertador não depender do servidor.
- **`spotify`** — o gateway executa, porque aqui há segredo, e segredo não desce
  pelo fio.
- **`search`** — a busca na internet. O gateway também executa (D24).
- **`clima`** — previsão do tempo e relógio. O gateway executa; como a busca,
  devolvem material para o modelo redigir.

- **`financas`** — perguntas ao Rui Finance, por MCP. O gateway executa e soma;
  também devolve material. Só leitura.
- **`lancar`** — lança gasto, com leitura de volta e um "sim" que não passa pelo
  modelo. A frase vai ao ar como está.
- **`caixinha_tools`** — timer, alarme, lembrete e atualização, na placa.

O que os dois primeiros têm em comum: o resultado já vem redigido para ser
falado, e vai ao ar sem uma segunda rodada de LLM. Ver D18 -- o modelo
reescrevendo isso perde item e custa segundos. A busca é a exceção: devolve
material para o modelo ler, e o turno segue para uma segunda rodada.
"""

from gateway.tools.caixinha_tools import CAIXINHA_TOOL_NAMES, CAIXINHA_TOOLS
from gateway.tools.clima import CLIMA_TOOL_NAMES, CLIMA_TOOLS, Clima, executar_clima
from gateway.tools.device_tools import DEVICE_TOOLS, TERMINAL_TOOLS, TOOL_TO_INTENT
from gateway.tools.financas import (
    FINANCAS_TOOL_NAMES,
    FINANCAS_TOOLS,
    Financas,
    executar_financas,
)
from gateway.tools.lancar import LANCAR_TOOL_NAMES, LANCAR_TOOLS, Lancador
from gateway.tools.search import (
    SEARCH_TOOLS,
    Brave,
    DuckDuckGo,
    Leitor,
    SearchProvider,
    executar_busca,
)
from gateway.tools.spotify import (
    SPOTIFY_TOOLS,
    SpotifyClient,
    SpotifyError,
    executar_spotify,
)

#: Toda ferramenta do Spotify também é terminal: a frase que o cliente devolve
#: ("Tocando Construcao, de Chico Buarque.") é a resposta.
SPOTIFY_TOOL_NAMES = frozenset(t.name for t in SPOTIFY_TOOLS)

#: A busca é a única ferramenta **não-terminal**: o que ela devolve é material
#: para o modelo ler, não a frase a ser falada. Por isso ela não entra em
#: nenhuma lista de terminais -- o turno segue para uma segunda rodada de LLM.
SEARCH_TOOL_NAMES = frozenset(t.name for t in SEARCH_TOOLS)

__all__ = [
    "CAIXINHA_TOOLS",
    "CAIXINHA_TOOL_NAMES",
    "LANCAR_TOOLS",
    "LANCAR_TOOL_NAMES",
    "Lancador",
    "CLIMA_TOOLS",
    "CLIMA_TOOL_NAMES",
    "Clima",
    "executar_clima",
    "FINANCAS_TOOLS",
    "FINANCAS_TOOL_NAMES",
    "Financas",
    "executar_financas",
    "SEARCH_TOOLS",
    "SEARCH_TOOL_NAMES",
    "SearchProvider",
    "Leitor",
    "DuckDuckGo",
    "Brave",
    "executar_busca",
    "DEVICE_TOOLS",
    "TERMINAL_TOOLS",
    "TOOL_TO_INTENT",
    "SPOTIFY_TOOLS",
    "SPOTIFY_TOOL_NAMES",
    "SpotifyClient",
    "SpotifyError",
    "executar_spotify",
]
