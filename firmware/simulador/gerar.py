"""O rosto da caixinha no PC, sem a placa.

    python firmware/simulador/gerar.py            # todas as cenas
    python firmware/simulador/gerar.py falando    # so uma

Compila o mesmo `rosto.c` que vai na placa e grava em `saida/` um GIF por cena e
`folha.png`, com um quadro de cada. Precisa de CMake, um compilador C e Pillow.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

AQUI = Path(__file__).parent
OBRA, SAIDA = AQUI / "build", AQUI / "saida"
CENAS = ["parado", "ouvindo", "pensando", "falando", "alegre", "confuso", "desligado", "dormindo", "noite",
         "volume", "bateria_baixa", "carregando", "debug", "aviso", "conversa"]
QUADRO = 480 * 480 * 2


def quadros(bruto: bytes) -> list[Image.Image]:
    return [Image.frombytes("RGB", (480, 480), bruto[i:i + QUADRO], "raw", "BGR;16")
            for i in range(0, len(bruto), QUADRO)]


def main(pedidas: list[str]) -> None:
    lvgl = os.environ.get("LVGL_DIR", "")
    subprocess.run(["cmake", "-S", AQUI, "-B", OBRA, f"-DLVGL_DIR={lvgl}"], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["cmake", "--build", OBRA, "--config", "Release", "-j"], check=True, stdout=subprocess.DEVNULL)
    exe = next(p for p in OBRA.rglob("simulador*") if p.is_file() and p.suffix in ("", ".exe"))
    SAIDA.mkdir(exist_ok=True)
    cenas = pedidas or CENAS
    folha = Image.new("RGB", (4 * 320, -(-len(cenas) // 4) * 350), "#30343c")
    for n, cena in enumerate(cenas):
        bruto = SAIDA / f"{cena}.raw"
        subprocess.run([exe, cena, bruto], check=True)
        fs = quadros(bruto.read_bytes())
        bruto.unlink()
        fs[0].save(SAIDA / f"{cena}.gif", save_all=True, append_images=fs[1:], duration=40, loop=0)
        x, y = n % 4 * 320, n // 4 * 350
        folha.paste(fs[len(fs) // 3].resize((310, 310)), (x + 5, y + 5))
        ImageDraw.Draw(folha).text((x + 10, y + 322), cena, fill="white", font_size=18)
    folha.save(SAIDA / "folha.png")
    print(SAIDA / "folha.png")


if __name__ == "__main__":
    main(sys.argv[1:])
