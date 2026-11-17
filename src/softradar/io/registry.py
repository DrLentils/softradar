"""Registro de lectores por extensión."""

from __future__ import annotations

import os
from collections.abc import Callable

from softradar.core.model import Radargram

Reader = Callable[[str], list[Radargram]]


def _read_dzt_with_gps(path: str) -> list[Radargram]:
    from softradar.io.dzg import gps_track_for
    from softradar.io.dzt import read_dzt

    rgs = read_dzt(path)
    base, _ = os.path.splitext(path)
    for ext in (".DZG", ".dzg", ".Dzg"):
        gps_path = base + ext
        if os.path.exists(gps_path):
            try:
                out = []
                for rg in rgs:
                    track = gps_track_for(gps_path, rg.n_traces)
                    out.append(rg.replace(gps=track) if track is not None else rg)
                rgs = out
            except OSError:
                pass
            break
    return rgs


READERS: dict[str, tuple[str, Reader]] = {
    ".dzt": ("GSSI DZT", _read_dzt_with_gps),
}


def file_filter() -> str:
    """Filtro para el diálogo de abrir archivo."""
    exts = " ".join(f"*{e} *{e.upper()}" for e in READERS)
    parts = [f"Radargramas soportados ({exts})"]
    parts += [f"{name} (*{e} *{e.upper()})" for e, (name, _) in READERS.items()]
    return ";;".join(parts)


def read_any(path: str) -> list[Radargram]:
    ext = os.path.splitext(path)[1].lower()
    if ext not in READERS:
        raise ValueError(f"Formato no soportado: «{ext}».")
    return READERS[ext][1](path)
