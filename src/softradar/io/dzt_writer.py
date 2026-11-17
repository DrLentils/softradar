"""Escritor DZT mínimo (un canal, 16 bits). Se usa para pruebas y archivos de demostración."""

from __future__ import annotations

import datetime as _dt
import os
import struct

import numpy as np

from softradar.io.dzt import HEADER_SIZE, encode_gssi_date

MARK_VALUE = 0xE800  # valor arbitrario distinto del normal en la 2.ª muestra


def write_dzt(
    path: str | os.PathLike,
    data: np.ndarray,
    range_ns: float,
    *,
    spm: float = 0.0,
    sps: float = 32.0,
    mpm: float = 0.0,
    epsr: float = 9.0,
    antenna: str = "5103",
    marks: list[int] | None = None,
    date: _dt.datetime | None = None,
    text: str = "",
) -> None:
    """Escribe ``data`` (muestras × trazas, valores en torno a 0) como DZT de 16 bits."""
    nsamp, ntr = data.shape
    peak = float(np.max(np.abs(data))) or 1.0
    scaled = np.clip(data / peak * 30000.0, -32767, 32767) + 32768.0
    raw = scaled.astype("<u2").T.copy()  # (ntr, nsamp)
    raw[:, 0] = 0xFFFF
    raw[:, 1] = 0xF000
    for m in marks or []:
        raw[m, 1] = MARK_VALUE

    h = bytearray(HEADER_SIZE)
    date = date or _dt.datetime(2026, 1, 1, 12, 0, 0)
    struct.pack_into("<HHHHh", h, 0, 0x00FF, HEADER_SIZE, nsamp, 16, 0)
    struct.pack_into("<fffff", h, 10, sps, spm, mpm, 0.0, range_ns)
    struct.pack_into("<H", h, 30, 0)
    struct.pack_into("<II", h, 32, encode_gssi_date(date), encode_gssi_date(date))
    text_b = text.encode("latin-1", errors="replace")[:300]
    struct.pack_into("<HHHHH", h, 40, 0, 0, 400 if text_b else 0, len(text_b), 0)
    struct.pack_into("<H", h, 50, 0)
    struct.pack_into("<H", h, 52, 1)
    struct.pack_into("<fff", h, 54, epsr, 0.0, range_ns * 0.1 / 2)
    h[98 : 98 + 14] = antenna.encode("latin-1")[:14].ljust(14, b"\x00")
    h[114 : 114 + 12] = os.path.basename(os.fspath(path)).encode("latin-1")[:12].ljust(12, b"\x00")
    if text_b:
        h[400 : 400 + len(text_b)] = text_b
    with open(path, "wb") as f:
        f.write(bytes(h))
        f.write(raw.tobytes())
