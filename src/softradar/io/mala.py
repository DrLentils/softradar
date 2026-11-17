"""Lector MALÅ: .RD3 (int16) o .RD7 (int32) + .RAD (encabezado «CLAVE:valor») + .COR (GPS).

Escrito a partir de la descripción pública del formato. Trazas consecutivas de ``SAMPLES``
muestras little-endian; ``FREQUENCY`` es la frecuencia de muestreo (MHz) → Δt = 1000/f ns.
"""

from __future__ import annotations

import logging
import os
import re

import numpy as np

from softradar.core.model import Radargram, velocity_from_epsr
from softradar.io.gps import find_companion, parse_mala_cor, track_from_points

log = logging.getLogger(__name__)


class MalaError(ValueError):
    pass


def read_rad(path: str | os.PathLike) -> dict:
    info = {}
    with open(path, encoding="latin-1", errors="replace") as f:
        for line in f:
            if ":" in line:
                k, v = line.split(":", 1)
                info[k.strip().upper()] = v.strip()
    return info


def _f(info: dict, key: str, default: float = 0.0) -> float:
    try:
        return float(info.get(key, "").replace(",", ".").split()[0])
    except (ValueError, IndexError):
        return default


def antenna_mhz_from_text(text: str) -> float | None:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(MHZ|GHZ)", text.upper())
    if not m:
        m2 = re.match(r"\s*(\d{2,4})\b", text)
        return float(m2.group(1)) if m2 else None
    v = float(m.group(1).replace(",", "."))
    return v * 1000 if m.group(2) == "GHZ" else v


def read_mala(path: str | os.PathLike) -> list[Radargram]:
    path = os.fspath(path)
    rad = find_companion(path, (".RAD",))
    if rad is None:
        raise MalaError("Falta el archivo de encabezado .RAD con el mismo nombre.")
    info = read_rad(rad)
    ext = os.path.splitext(path)[1].lower()
    dtype = "<i4" if ext == ".rd7" else "<i2"
    ns = int(_f(info, "SAMPLES"))
    if not 4 <= ns <= 65535:
        raise MalaError(f"Muestras por traza fuera de rango en el .RAD: {ns}.")
    raw = np.fromfile(path, dtype=dtype)
    ntr = raw.size // ns
    if ntr < 1:
        raise MalaError("El archivo no contiene trazas completas.")
    warnings = []
    if raw.size % ns:
        warnings.append(f"Se descartan {raw.size % ns} muestras finales (archivo posiblemente truncado).")
    last = int(_f(info, "LAST TRACE", ntr))
    if last and last != ntr:
        warnings.append(f"El .RAD indica {last} trazas y el archivo contiene {ntr}; se usan las del archivo.")
    data = raw[: ntr * ns].reshape(ntr, ns).T.astype(np.float32)
    fs = _f(info, "FREQUENCY")
    window = _f(info, "TIMEWINDOW")
    if fs > 0:
        dt = 1000.0 / fs
    elif window > 0:
        dt = window / ns
    else:
        raise MalaError("No se encontró la frecuencia de muestreo (FREQUENCY) ni la ventana (TIMEWINDOW).")
    dx = _f(info, "DISTANCE INTERVAL")
    start = _f(info, "START POSITION")
    calibrated = dx > 1e-9 and info.get("DISTANCE FLAG", "1").strip() != "0"
    x = start + dx * np.arange(ntr) if calibrated else np.arange(ntr, dtype=np.float64)
    ant = info.get("ANTENNAS", "")
    freq = antenna_mhz_from_text(ant) if ant else None
    gps = None
    cor = find_companion(path, (".COR",))
    if cor:
        try:
            gps = track_from_points(parse_mala_cor(cor), ntr)
        except OSError as exc:
            warnings.append(f"No se pudo leer el GPS: {exc}")
    for w in warnings:
        log.warning(w)
    header = {"format": f"MALÅ {ext[1:].upper()}", "info": info, "warnings": warnings, "file_size": raw.nbytes,
              "n_traces": ntr}
    header["summary"] = [
        ("Archivo", os.path.basename(path)), ("Formato", f"MALÅ (.{ext[1:].upper()} + .RAD)"),
        ("Antena", ant or "—"), ("Frecuencia de antena", f"{freq:g} MHz" if freq else "desconocida"),
        ("Muestras por traza", str(ns)), ("Número de trazas", str(ntr)),
        ("Frecuencia de muestreo", f"{fs:g} MHz" if fs else "—"),
        ("Intervalo de muestreo", f"{dt:.4f} ns".replace(".", ",")),
        ("Ventana de tiempo", f"{window:g} ns" if window else "—"),
        ("Distancia entre trazas", f"{dx:g} m" if calibrated else "sin calibrar"),
        ("Separación de antenas", info.get("ANTENNA SEPARATION", "—")), ("Operador", info.get("OPERATOR", "—")),
        ("Sitio", info.get("SITE", "—")), ("GPS", os.path.basename(cor) if gps is not None else "no"),
    ] + [("Advertencia", w) for w in warnings]
    return [Radargram(
        data=data, dt_ns=dt, x_m=np.asarray(x, dtype=np.float64), v_m_ns=velocity_from_epsr(9.0),
        antenna_mhz=freq, distance_calibrated=calibrated, gps=gps, header=header, source_path=path,
    )]


def write_mala(path: str | os.PathLike, data: np.ndarray, dt_ns: float, dx_m: float, antenna: str = "500 MHz",
               bits32: bool = False) -> None:
    """Escritor mínimo (pruebas)."""
    path = os.fspath(path)
    ns, ntr = data.shape
    peak = float(np.max(np.abs(data))) or 1.0
    lim = 2_000_000_000 if bits32 else 30000
    q = np.round(data / peak * lim).astype("<i4" if bits32 else "<i2")
    q.T.tofile(path)
    with open(os.path.splitext(path)[0] + ".rad", "w", encoding="latin-1") as f:
        f.write(f"SAMPLES:{ns}\nFREQUENCY:{1000.0 / dt_ns:.6f}\nFREQUENCY STEPS:20\nSIGNAL POSITION:0\n"
                f"DISTANCE FLAG:1\nTIME FLAG:0\nDISTANCE INTERVAL:{dx_m:.6f}\nOPERATOR:Prueba\nSITE:Bogota\n"
                f"ANTENNAS:{antenna}\nANTENNA SEPARATION:0.18\nTIMEWINDOW:{ns * dt_ns:.3f}\n"
                f"LAST TRACE:{ntr}\nSTART POSITION:0\n")
