"""Lector Sensors & Software pulseEKKO / Noggin: .DT1 (datos) + .HD (encabezado de texto) + .GPS.

Escrito a partir de la descripción pública del formato (no deriva de código GPL):
- .HD: líneas «CLAVE = valor» (NUMBER OF TRACES, NUMBER OF PTS/TRC, TIMEZERO AT POINT,
  TOTAL TIME WINDOW, STARTING POSITION, STEP SIZE USED, POSITION UNITS, NOMINAL FREQUENCY…).
- .DT1: por traza, 128 bytes de encabezado (float32 little-endian: n.º de traza, posición,
  puntos, topografía, —, bytes por punto, ventana, apilamientos, GPS X/Y/Z en float64, …,
  ajuste de tiempo cero, …) seguidos de los datos (int16; 4 bytes por punto → float32 o int32).
Eje de tiempo: ``TOTAL TIME WINDOW`` cubre de la primera a la última muestra (Δt = ventana/(n−1)).
"""

from __future__ import annotations

import logging
import os
import re

import numpy as np

from softradar.core.model import Radargram, velocity_from_epsr
from softradar.io.gps import find_companion, parse_pulseekko_gps, track_from_points

log = logging.getLogger(__name__)
TRACE_HEADER = 128
FT = 0.3048


class Dt1Error(ValueError):
    pass


def read_hd(path: str | os.PathLike) -> dict:
    info: dict = {"_lines": []}
    with open(path, encoding="latin-1", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            m = re.match(r"^(.+?)\s*=\s*(.*)$", line)
            if m:
                info[m.group(1).strip().upper()] = m.group(2).strip()
            else:
                info["_lines"].append(line)
    return info


def _num(info: dict, key: str, default: float | None = None) -> float | None:
    v = info.get(key)
    if v is None or v == "":
        return default
    try:
        return float(v.replace(",", ".").split()[0])
    except ValueError:
        return default


def read_dt1(path: str | os.PathLike) -> list[Radargram]:
    path = os.fspath(path)
    hd_path = find_companion(path, (".HD",))
    if hd_path is None:
        raise Dt1Error("Falta el archivo de encabezado .HD con el mismo nombre del .DT1.")
    info = read_hd(hd_path)
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) < TRACE_HEADER + 4:
        raise Dt1Error("Archivo .DT1 demasiado corto.")
    first = np.frombuffer(raw, dtype="<f4", count=32)
    npts = int(_num(info, "NUMBER OF PTS/TRC", 0) or round(first[2]))
    bpp = int(round(first[5])) if int(round(first[5])) in (2, 4) else 2
    if not 4 <= npts <= 65535:
        raise Dt1Error(f"Muestras por traza fuera de rango: {npts}.")
    trace_len = TRACE_HEADER + npts * bpp
    ntr = len(raw) // trace_len
    if ntr < 1:
        raise Dt1Error("El archivo no contiene trazas completas.")
    warnings = []
    if len(raw) % trace_len:
        warnings.append(f"Se descartan {len(raw) % trace_len} bytes finales (archivo posiblemente truncado).")
    n_hd = int(_num(info, "NUMBER OF TRACES", ntr) or ntr)
    if n_hd != ntr:
        warnings.append(f"El .HD indica {n_hd} trazas y el .DT1 contiene {ntr}; se usan las del .DT1.")
    buf = np.frombuffer(raw, dtype=np.uint8, count=ntr * trace_len).reshape(ntr, trace_len)
    hdr = buf[:, :TRACE_HEADER].copy().view("<f4").reshape(ntr, 32)
    payload = buf[:, TRACE_HEADER:].copy()
    if bpp == 2:
        data = payload.view("<i2").astype(np.float32)
    else:
        data = payload.view("<f4").astype(np.float32)
        if not np.all(np.isfinite(data)) or np.nanmax(np.abs(data)) > 1e12:
            data = payload.view("<i4").astype(np.float32)
    data = data.reshape(ntr, npts).T

    window = _num(info, "TOTAL TIME WINDOW") or float(hdr[0, 6])
    if not window or window <= 0:
        raise Dt1Error("Ventana de tiempo (TOTAL TIME WINDOW) inválida.")
    dt = window / (npts - 1)
    tz = _num(info, "TIMEZERO AT POINT", 0.0) or 0.0
    units = (info.get("POSITION UNITS") or "m").strip().lower()
    scale = FT if units.startswith("f") else 1.0
    step = (_num(info, "STEP SIZE USED", 0.0) or 0.0) * scale
    pos = hdr[:, 1].astype(np.float64) * scale
    if np.all(np.diff(pos) > 0):
        x, calibrated = pos, True
    elif step > 0:
        x, calibrated = (_num(info, "STARTING POSITION", 0.0) or 0.0) * scale + step * np.arange(ntr), True
    else:
        x, calibrated = np.arange(ntr, dtype=np.float64), False
    freq = _num(info, "NOMINAL FREQUENCY")
    marks = np.flatnonzero(hdr[:, 26] > 0)  # traza con comentario: se toma como marca

    gps = None
    gps_path = find_companion(path, (".GPS",))
    if gps_path:
        try:
            gps = track_from_points(parse_pulseekko_gps(gps_path), ntr)
        except OSError as exc:
            warnings.append(f"No se pudo leer el GPS: {exc}")
    topo = hdr[:, 3].astype(np.float64)
    if gps is None and np.any(topo != 0):
        warnings.append("El .DT1 trae elevaciones (topografía) pero no coordenadas.")
    for w in warnings:
        log.warning(w)
    header = {
        "format": "pulseEKKO DT1", "info": {k: v for k, v in info.items() if k != "_lines"},
        "warnings": warnings, "topography_m": topo * scale, "file_size": len(raw), "n_traces": ntr,
    }
    header["summary"] = [
        ("Archivo", os.path.basename(path)), ("Formato", "Sensors & Software pulseEKKO (.DT1 + .HD)"),
        ("Equipo / fecha", " · ".join(info["_lines"][1:3]) or "—"),
        ("Frecuencia nominal", f"{freq:g} MHz" if freq else "—"),
        ("Muestras por traza", str(npts)), ("Número de trazas", str(ntr)),
        ("Ventana de tiempo", f"{window:g} ns"), ("Intervalo de muestreo", f"{dt:.4f} ns".replace(".", ",")),
        ("Tiempo cero en la muestra", f"{tz:g}"), ("Bytes por muestra", str(bpp)),
        ("Paso entre trazas", f"{step:g} m" if step else "—"),
        ("Separación de antenas", info.get("ANTENNA SEPARATION", "—")),
        ("Apilamientos", info.get("NUMBER OF STACKS", "—")), ("Modo", info.get("SURVEY MODE", "—")),
        ("GPS", os.path.basename(gps_path) if gps is not None else "no"),
    ] + [("Advertencia", w) for w in warnings]
    return [Radargram(
        data=np.ascontiguousarray(data), dt_ns=dt, x_m=np.asarray(x, dtype=np.float64), t0_ns=-tz * dt,
        v_m_ns=velocity_from_epsr(9.0), antenna_mhz=freq, distance_calibrated=calibrated,
        marks=marks.astype(np.int64), gps=gps, header=header, source_path=path,
    )]


def write_dt1(path: str | os.PathLike, data: np.ndarray, window_ns: float, step_m: float, freq_mhz: float = 100.0,
              tz_point: float = 0.0, positions: np.ndarray | None = None, topo: np.ndarray | None = None,
              comments: list[int] | None = None) -> None:
    """Escritor mínimo (pruebas): int16, un .HD con las claves habituales."""
    path = os.fspath(path)
    npts, ntr = data.shape
    peak = float(np.max(np.abs(data))) or 1.0
    q = np.clip(np.round(data / peak * 30000), -32767, 32767).astype("<i2")
    pos = positions if positions is not None else np.arange(ntr) * step_m
    with open(path, "wb") as f:
        for i in range(ntr):
            h = np.zeros(32, dtype="<f4")
            h[0], h[1], h[2], h[5], h[6], h[7] = i + 1, pos[i], npts, 2, window_ns, 16
            if topo is not None:
                h[3] = topo[i]
            if comments and i in comments:
                h[26] = 1
            f.write(h.tobytes())
            f.write(q[:, i].tobytes())
    base, _ = os.path.splitext(path)
    with open(base + ".HD", "w", encoding="latin-1") as f:
        f.write("1234\nData Collected with pulseEKKO PRO\n2026-Nov-17\n")
        f.write(f"NUMBER OF TRACES   = {ntr}\nNUMBER OF PTS/TRC  = {npts}\nTIMEZERO AT POINT  = {tz_point}\n")
        f.write(f"TOTAL TIME WINDOW  = {window_ns}\nSTARTING POSITION  = {pos[0]}\nFINAL POSITION     = {pos[-1]}\n")
        f.write(f"STEP SIZE USED     = {step_m}\nPOSITION UNITS     = m\nNOMINAL FREQUENCY  = {freq_mhz}\n")
        f.write("ANTENNA SEPARATION = 1\nPULSER VOLTAGE (V) = 400\nNUMBER OF STACKS   = 16\n"
                "SURVEY MODE        = Reflection\n")
