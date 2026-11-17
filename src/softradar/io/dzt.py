"""Lector de archivos GSSI .DZT (SIR 3000 y compatibles).

Implementación propia escrita a partir de la descripción pública del encabezado GSSI
(estructura de 1024 bytes por canal, little-endian). No deriva de código GPL.

Estructura del encabezado usada (offset en bytes):
    0  rh_tag (u16)        2  rh_data (u16)       4  rh_nsamp (u16)     6  rh_bits (u16)
    8  rh_zero (i16)       10 rhf_sps (f32)       14 rhf_spm (f32)      18 rhf_mpm (f32)
    22 rhf_position (f32)  26 rhf_range (f32)     30 rh_npass (u16)     32 rhb_cdt (u32)
    36 rhb_mdt (u32)       40 rh_rgain (u16)      42 rh_nrgain (u16)    44 rh_text (u16)
    46 rh_ntext (u16)      48 rh_proc (u16)       50 rh_nproc (u16)     52 rh_nchan (u16)
    54 rhf_epsr (f32)      58 rhf_top (f32)       62 rhf_depth (f32)    97 rh_dtype (u8)
    98 rh_antname (14 c)   113 rh_system (u8)     114 rh_name (12 c)    126 rh_chksum (u16)

Datos: trazas intercaladas por canal (canal 0, canal 1, ..., canal 0, ...).
8 y 16 bits sin signo (se resta el punto medio); 32 bits con signo.
Las dos primeras muestras de cada traza guardan información de la traza/marca de usuario:
se usan para detectar marcas y luego se reemplazan por la tercera muestra.
"""

from __future__ import annotations

import datetime as _dt
import logging
import math
import os
import re
import struct
from typing import Any

import numpy as np

from softradar.core.model import Radargram, velocity_from_epsr

HEADER_SIZE = 1024
MAX_SAMPLES = 32768
MAX_CHANNELS = 16
MAX_RANGE_NS = 100_000.0

log = logging.getLogger(__name__)

_FIELDS = [
    # nombre, formato struct, offset
    ("rh_tag", "H", 0), ("rh_data", "H", 2), ("rh_nsamp", "H", 4), ("rh_bits", "H", 6),
    ("rh_zero", "h", 8), ("rhf_sps", "f", 10), ("rhf_spm", "f", 14), ("rhf_mpm", "f", 18),
    ("rhf_position", "f", 22), ("rhf_range", "f", 26), ("rh_npass", "H", 30),
    ("rhb_cdt", "I", 32), ("rhb_mdt", "I", 36), ("rh_rgain", "H", 40), ("rh_nrgain", "H", 42),
    ("rh_text", "H", 44), ("rh_ntext", "H", 46), ("rh_proc", "H", 48), ("rh_nproc", "H", 50),
    ("rh_nchan", "H", 52), ("rhf_epsr", "f", 54), ("rhf_top", "f", 58), ("rhf_depth", "f", 62),
    ("rh_dtype", "B", 97), ("rh_system", "B", 113), ("rh_chksum", "H", 126),
]

# Frecuencia central (MHz) de modelos de antena GSSI comunes. El usuario puede corregirla.
ANTENNA_MHZ: dict[str, float] = {
    "3101": 900, "3101A": 900, "3101D": 900, "5100": 1500, "5100B": 1500,
    "51600": 1600, "51600S": 1600, "52600": 2600, "52600S": 2600, "62000": 2000,
    "62000-003": 2000, "62300": 300, "62300XT": 300, "3102": 500, "3102A": 500,
    "5103": 400, "5103A": 400, "50400": 400, "50400S": 400, "50270": 270, "50270S": 270,
    "5106": 200, "5106A": 200, "3207": 100, "3207AP": 100, "50300": 300, "50300S": 300,
    "4108": 1000, "4105": 2000, "4105NR": 2000, "3200": 40, "3200MLF": 40,
}


class DztError(ValueError):
    pass


def decode_gssi_date(value: int) -> _dt.datetime | None:
    """Fecha empaquetada en 32 bits: seg/2 (5) | min (6) | hora (5) | día (5) | mes (4) | año-1980 (7)."""
    if not value:
        return None
    sec = (value & 0x1F) * 2
    minute = (value >> 5) & 0x3F
    hour = (value >> 11) & 0x1F
    day = (value >> 16) & 0x1F
    month = (value >> 21) & 0x0F
    year = ((value >> 25) & 0x7F) + 1980
    try:
        return _dt.datetime(year, month, day, hour, minute, min(sec, 59))
    except ValueError:
        return None


def encode_gssi_date(d: _dt.datetime) -> int:
    return (
        (d.second // 2)
        | (d.minute << 5)
        | (d.hour << 11)
        | (d.day << 16)
        | (d.month << 21)
        | ((d.year - 1980) << 25)
    )


def antenna_frequency(name: str) -> float | None:
    """Frecuencia central (MHz) a partir del nombre de antena del encabezado."""
    clean = name.strip().upper().replace(" ", "")
    if not clean:
        return None
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*MHZ", clean)
    if m:
        return float(m.group(1).replace(",", "."))
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*GHZ", clean)
    if m:
        return float(m.group(1).replace(",", ".")) * 1000
    for key in sorted(ANTENNA_MHZ, key=len, reverse=True):
        if clean.startswith(key):
            return float(ANTENNA_MHZ[key])
    return None


def _cstr(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("latin-1", errors="replace").strip()


def read_header(buf: bytes) -> dict[str, Any]:
    """Decodifica un encabezado de 1024 bytes y valida sus campos con criterios físicos.

    La etiqueta ``rh_tag`` no se usa para rechazar el archivo: varía entre equipos y versiones
    de firmware (p. ej. 0x00FF, 0x01FF o 0x0700 en un SIR 3000), así que un valor inesperado
    solo genera una advertencia (registro y ``h["warnings"]``).
    """
    if len(buf) < HEADER_SIZE:
        raise DztError("Archivo demasiado corto para ser un DZT (encabezado incompleto).")
    h: dict[str, Any] = {"warnings": []}
    for name, fmt, off in _FIELDS:
        h[name] = struct.unpack_from("<" + fmt, buf, off)[0]
    h["rh_antname"] = _cstr(buf[98:112])
    h["rh_name"] = _cstr(buf[114:126])
    if h["rh_tag"] & 0xFF != 0xFF:
        msg = f"Etiqueta de encabezado no estándar (0x{h['rh_tag']:04X}); se continúa la lectura."
        log.warning(msg)
        h["warnings"].append(msg)
    if h["rh_bits"] not in (8, 16, 32):
        raise DztError(f"Bits por muestra no soportados: {h['rh_bits']} (se esperan 8, 16 o 32).")
    if not 4 <= h["rh_nsamp"] <= MAX_SAMPLES:
        raise DztError(f"Muestras por traza fuera de rango: {h['rh_nsamp']} (4 – {MAX_SAMPLES}).")
    if h["rh_nchan"] > MAX_CHANNELS:
        raise DztError(f"Número de canales fuera de rango: {h['rh_nchan']} (1 – {MAX_CHANNELS}).")
    h["rh_nchan"] = max(1, h["rh_nchan"])
    h["created"] = decode_gssi_date(h["rhb_cdt"])
    h["modified"] = decode_gssi_date(h["rhb_mdt"])
    # Texto libre (comentarios del operador), si existe
    if h["rh_ntext"] and h["rh_text"] + h["rh_ntext"] <= HEADER_SIZE:
        h["text"] = _cstr(buf[h["rh_text"] : h["rh_text"] + h["rh_ntext"]])
    else:
        h["text"] = ""
    return h


def data_offset(h: dict[str, Any]) -> int:
    """Inicio de los datos. Si rh_data < 1024 está expresado en bloques de 1024 bytes."""
    rd = h["rh_data"]
    off = rd * HEADER_SIZE if rd < HEADER_SIZE else rd
    return max(off, HEADER_SIZE * h["rh_nchan"])


def _detect_marks(info_row: np.ndarray) -> np.ndarray:
    """Marcas de usuario: trazas cuya 2.ª muestra difiere del valor más frecuente."""
    if info_row.size == 0:
        return np.zeros(0, dtype=np.int64)
    vals, counts = np.unique(info_row, return_counts=True)
    normal = vals[np.argmax(counts)]
    idx = np.flatnonzero(info_row != normal)
    # Si más del 20 % "difieren", no es un patrón de marcas (p. ej. contador de trazas).
    if idx.size > 0.2 * info_row.size:
        return np.zeros(0, dtype=np.int64)
    return idx.astype(np.int64)


def read_dzt(path: str | os.PathLike) -> list[Radargram]:
    """Lee un .DZT y devuelve un Radargram por canal."""
    path = os.fspath(path)
    with open(path, "rb") as f:
        raw = f.read()
    h = read_header(raw[:HEADER_SIZE])
    nchan = h["rh_nchan"]
    if len(raw) < HEADER_SIZE * nchan:
        raise DztError(
            f"Archivo truncado: el encabezado declara {nchan} canales ({HEADER_SIZE * nchan} bytes) "
            f"pero el archivo tiene {len(raw)} bytes."
        )
    headers = [h] + [
        read_header(raw[i * HEADER_SIZE : (i + 1) * HEADER_SIZE]) for i in range(1, nchan)
    ]
    off = data_offset(h)
    if off >= len(raw):
        raise DztError(f"Inicio de datos ({off} bytes) más allá del final del archivo ({len(raw)} bytes).")
    nsamp = h["rh_nsamp"]
    bits = h["rh_bits"]
    dtype = {8: np.uint8, 16: np.uint16, 32: np.int32}[bits]
    itemsize = np.dtype(dtype).itemsize
    nbytes = len(raw) - off
    trace_bytes = nsamp * itemsize
    ntr_total = nbytes // trace_bytes
    if ntr_total < nchan:
        raise DztError(
            f"El archivo no contiene trazas completas: {nbytes} bytes de datos y cada traza ocupa "
            f"{trace_bytes} bytes ({nsamp} muestras × {bits} bits)."
        )
    leftover = nbytes - (ntr_total - ntr_total % nchan) * trace_bytes
    if leftover:
        msg = (
            f"El tamaño de los datos ({nbytes} bytes) no es múltiplo de la traza ({trace_bytes} bytes"
            f" × {nchan} canal(es)); se descartan {leftover} bytes finales (archivo posiblemente truncado)."
        )
        log.warning(msg)
        h["warnings"].append(msg)
    ntr_total -= ntr_total % nchan
    arr = np.frombuffer(raw, dtype=f"<{np.dtype(dtype).str[1:]}", count=ntr_total * nsamp, offset=off)
    arr = arr.reshape(ntr_total, nsamp)

    out: list[Radargram] = []
    for c in range(nchan):
        hc = headers[c]
        block = arr[c::nchan].T  # (nsamp, ntr)
        marks = _detect_marks(block[1].astype(np.int64))
        if bits == 32:
            data = block.astype(np.float32)
        else:
            data = block.astype(np.float32) - float(2 ** (bits - 1))
        data[0] = data[2]
        data[1] = data[2]

        rng = float(hc["rhf_range"]) or float(h["rhf_range"])
        if not math.isfinite(rng) or not 0 < rng <= MAX_RANGE_NS:
            raise DztError(f"Rango de tiempo (rhf_range) inválido en el encabezado: {rng} ns.")
        dt_ns = rng / nsamp
        spm = float(hc["rhf_spm"])
        ntr = data.shape[1]
        if spm > 0:
            x = np.arange(ntr, dtype=np.float64) / spm
            calibrated = True
        else:
            x = np.arange(ntr, dtype=np.float64)
            calibrated = False
        epsr = float(hc["rhf_epsr"]) if 1.0 <= hc["rhf_epsr"] <= 81.0 else 9.0
        hc = dict(hc)
        hc["warnings"] = list(dict.fromkeys(h["warnings"] + hc["warnings"]))
        hc["channel"] = c
        hc["file_size"] = len(raw)
        hc["n_traces"] = ntr
        out.append(
            Radargram(
                data=data,
                dt_ns=dt_ns,
                x_m=x,
                t0_ns=0.0,
                v_m_ns=velocity_from_epsr(epsr),
                antenna_mhz=antenna_frequency(hc["rh_antname"]),
                distance_calibrated=calibrated,
                marks=marks,
                header=hc,
                source_path=path,
                channel=c,
            )
        )
    return out


def header_summary(rg: Radargram) -> list[tuple[str, str]]:
    """Campos del encabezado en español, listos para mostrar."""
    h = rg.header
    fmt = lambda v, d=2: f"{v:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")  # noqa: E731
    created = h.get("created")
    rows = [
        ("Archivo", os.path.basename(rg.source_path)),
        ("Canal", f"{rg.channel + 1} de {h.get('rh_nchan', 1)}"),
        ("Antena (modelo)", h.get("rh_antname") or "—"),
        ("Frecuencia de antena", f"{fmt(rg.antenna_mhz, 0)} MHz" if rg.antenna_mhz else "desconocida"),
        ("Muestras por traza", str(rg.n_samples)),
        ("Número de trazas", f"{rg.n_traces:,}".replace(",", ".")),
        ("Rango de tiempo", f"{fmt(h.get('rhf_range', 0), 1)} ns"),
        ("Intervalo de muestreo", f"{fmt(rg.dt_ns, 4)} ns"),
        ("Frecuencia de muestreo", f"{fmt(rg.fs_mhz, 0)} MHz"),
        ("Bits por muestra", str(h.get("rh_bits", ""))),
        ("Trazas por segundo", fmt(h.get("rhf_sps", 0), 2)),
        ("Trazas por metro", fmt(h.get("rhf_spm", 0), 2) if h.get("rhf_spm") else "0 (sin rueda)"),
        ("Metros por marca", fmt(h.get("rhf_mpm", 0), 2)),
        ("Marcas de usuario", str(len(rg.marks))),
        ("Constante dieléctrica (εr)", fmt(h.get("rhf_epsr", 0), 2)),
        ("Velocidad (de εr)", f"{fmt(rg.v_m_ns, 4)} m/ns"),
        ("Posición (offset)", f"{fmt(h.get('rhf_position', 0), 2)} ns"),
        ("Profundidad nominal", f"{fmt(h.get('rhf_depth', 0), 2)} m"),
        ("Fecha de adquisición", created.strftime("%Y-%m-%d %H:%M:%S") if created else "—"),
        ("Comentario", h.get("text") or "—"),
    ]
    for w in h.get("warnings", []):
        rows.append(("Advertencia", w))
    return rows
