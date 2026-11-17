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


def _read_dt1(path: str) -> list[Radargram]:
    from softradar.io.dt1 import read_dt1

    return read_dt1(path)


def _read_mala(path: str) -> list[Radargram]:
    from softradar.io.mala import read_mala

    return read_mala(path)


def _read_segy(path: str) -> list[Radargram]:
    from softradar.io.segy import read_segy

    return read_segy(path)


def _read_ascii(path: str) -> list[Radargram]:
    from softradar.io.ascii import read_ascii

    return read_ascii(path)


READERS: dict[str, tuple[str, Reader]] = {
    ".dzt": ("GSSI DZT", _read_dzt_with_gps),
    ".dt1": ("Sensors & Software DT1", _read_dt1),
    ".rd3": ("MALÅ RD3", _read_mala),
    ".rd7": ("MALÅ RD7", _read_mala),
    ".sgy": ("SEG-Y", _read_segy),
    ".segy": ("SEG-Y", _read_segy),
    ".txt": ("Texto ASCII", _read_ascii),
    ".asc": ("Texto ASCII", _read_ascii),
    ".dat": ("Texto ASCII", _read_ascii),
    ".csv": ("Texto ASCII", _read_ascii),
}
ASCII_EXTS = (".txt", ".asc", ".dat", ".csv")
# Archivos que se pueden elegir en lugar del de datos (se abre el de datos asociado)
COMPANIONS = {".hd": (".dt1",), ".rad": (".rd3", ".rd7")}


def file_filter() -> str:
    """Filtro para el diálogo de abrir archivo."""
    all_exts = list(READERS) + list(COMPANIONS)
    exts = " ".join(f"*{e} *{e.upper()}" for e in all_exts)
    parts = [f"Radargramas soportados ({exts})"]
    by_name: dict[str, list[str]] = {}
    for e, (name, _) in READERS.items():
        by_name.setdefault(name, []).append(e)
    parts += [f"{name} ({' '.join(f'*{e} *{e.upper()}' for e in es)})" for name, es in by_name.items()]
    return ";;".join(parts)


def resolve_data_path(path: str) -> str:
    """Si se eligió un encabezado (.HD, .RAD), devuelve el archivo de datos asociado."""
    from softradar.io.gps import actual_name

    base, ext = os.path.splitext(path)
    for data_ext in COMPANIONS.get(ext.lower(), ()):
        found = actual_name(base + data_ext)
        if found:
            return found
    return path


def is_ascii(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in ASCII_EXTS


def read_any(path: str) -> list[Radargram]:
    path = resolve_data_path(path)
    ext = os.path.splitext(path)[1].lower()
    if ext not in READERS:
        raise ValueError(f"Formato no soportado: «{ext}».")
    return READERS[ext][1](path)
