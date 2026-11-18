"""Genera packaging/SoftRadar.icns (radargrama estilizado) con Pillow + iconutil. Uso: python make_icon.py"""

import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))


def base_icon(size: int = 1024) -> Image.Image:
    n = size
    y, x = np.mgrid[0:n, 0:n].astype(np.float64) / n
    # fondo: radargrama con capas e hipérbola
    t = y * 30
    layers = np.sin(2 * np.pi * (t + 0.6 * np.sin(4 * x))) * np.exp(-1.2 * y)
    hyp = np.sqrt(0.18**2 + ((x - 0.5) * 1.1) ** 2)
    pipe = np.cos(2 * np.pi * (y - hyp) * 22) * np.exp(-(((y - hyp) * 22) ** 2)) * 1.6
    img = np.clip(0.5 + 0.28 * layers + 0.35 * pipe, 0, 1)
    rgb = np.stack([0.10 + 0.55 * img, 0.18 + 0.60 * img, 0.30 + 0.62 * img], axis=-1)
    im = Image.fromarray((rgb * 255).astype(np.uint8), "RGB").convert("RGBA")
    # esquinas redondeadas (estilo macOS) y margen
    mask = Image.new("L", (n, n), 0)
    pad = int(n * 0.09)
    ImageDraw.Draw(mask).rounded_rectangle([pad, pad, n - pad, n - pad], radius=int(n * 0.18), fill=255)
    out = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    shadow = mask.filter(ImageFilter.GaussianBlur(n * 0.015))
    out.paste((0, 0, 0, 90), (0, int(n * 0.01)), shadow)
    out.paste(im, (0, 0), mask)
    d = ImageDraw.Draw(out)
    d.rounded_rectangle([pad, pad, n - pad, n - pad], radius=int(n * 0.18), outline=(255, 255, 255, 70),
                        width=max(2, n // 128))
    return out


def main() -> int:
    if shutil.which("iconutil") is None:
        print("iconutil no disponible (solo macOS)")
        return 1
    big = base_icon()
    with tempfile.TemporaryDirectory() as d:
        iconset = os.path.join(d, "SoftRadar.iconset")
        os.makedirs(iconset)
        for s in (16, 32, 128, 256, 512):
            big.resize((s, s), Image.LANCZOS).save(os.path.join(iconset, f"icon_{s}x{s}.png"))
            big.resize((2 * s, 2 * s), Image.LANCZOS).save(os.path.join(iconset, f"icon_{s}x{s}@2x.png"))
        out = os.path.join(HERE, "SoftRadar.icns")
        subprocess.run(["iconutil", "-c", "icns", iconset, "-o", out], check=True)
    big.resize((256, 256), Image.LANCZOS).save(os.path.join(HERE, "SoftRadar_256.png"))
    print("Ícono:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
