"""Mínimo de macOS que exigen las ruedas binarias instaladas (máximo de sus etiquetas macosx_X_Y).

Uso: python packaging/min_macos.py  → imprime p. ej. «15.0» y, con -v, qué paquete lo fija.
"""

import re
import sys
from importlib import metadata


def requirements() -> list[tuple[tuple[int, int], str]]:
    out = []
    for dist in metadata.distributions():
        wheel = dist.read_text("WHEEL") or ""
        for tag in re.findall(r"^Tag:\s*(\S+)", wheel, re.M):
            m = re.search(r"macosx_(\d+)_(\d+)_", tag)
            if m:
                out.append(((int(m.group(1)), int(m.group(2))), f"{dist.metadata['Name']} {dist.version} ({tag})"))
    return sorted(out)


if __name__ == "__main__":
    reqs = requirements()
    (major, minor), who = reqs[-1] if reqs else ((11, 0), "—")
    if "-v" in sys.argv:
        for (a, b), w in reqs[-5:]:
            print(f"{a}.{b}\t{w}", file=sys.stderr)
    print(f"{max(major, 11)}.{minor if major >= 11 else 0}")
