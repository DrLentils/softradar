"""GPS de los distintos equipos → posición WGS84 por traza.

- GSSI .DZG: bloques ``$GSSIS,<traza>,…`` + NMEA (ver io/dzg.py).
- Sensors & Software .GPS: «Trace #N at position X» seguido de NMEA GGA.
- MALÅ .COR: tabla «traza fecha hora lat N/S lon E/W elevación M calidad».
Sin Qt.
"""

from __future__ import annotations

import os
import re

import numpy as np

from softradar.core.model import GpsTrack


def nmea_coord(value: str, hemi: str) -> float:
    """ddmm.mmmm / dddmm.mmmm → grados decimales."""
    if not value:
        raise ValueError
    dot = value.index(".") if "." in value else len(value)
    out = float(value[: dot - 2]) + float(value[dot - 2:]) / 60.0
    return -out if hemi in ("S", "W") else out


def parse_gga(line: str) -> tuple[float, float, float] | None:
    """Sentencia GGA → (lon, lat, elev) o None si no hay solución."""
    parts = line.split("*", 1)[0].split(",")
    if not parts[0].endswith("GGA") or len(parts) < 10 or parts[6] in ("", "0"):
        return None
    try:
        lat = nmea_coord(parts[2], parts[3])
        lon = nmea_coord(parts[4], parts[5])
        elev = float(parts[9]) if parts[9] else np.nan
    except (ValueError, IndexError):
        return None
    return lon, lat, elev


def track_from_points(pts: np.ndarray, n_traces: int) -> GpsTrack | None:
    """(traza, lon, lat, elev) → posición interpolada por traza (constante en los extremos)."""
    pts = np.asarray(pts, dtype=np.float64).reshape(-1, 4)
    if len(pts) < 2:
        return None
    pts = pts[np.argsort(pts[:, 0], kind="stable")]
    _, uniq = np.unique(pts[:, 0], return_index=True)
    pts = pts[uniq]
    if len(pts) < 2:
        return None
    tr = np.arange(n_traces, dtype=np.float64)
    lon = np.interp(tr, pts[:, 0], pts[:, 1])
    lat = np.interp(tr, pts[:, 0], pts[:, 2])
    ok = ~np.isnan(pts[:, 3])
    elev = np.interp(tr, pts[ok, 0], pts[ok, 3]) if ok.sum() >= 1 else np.full(n_traces, np.nan)
    return GpsTrack(lon=lon, lat=lat, elev_m=elev)


_TRACE_RE = re.compile(r"trace\s*#?\s*(\d+)", re.IGNORECASE)


def parse_pulseekko_gps(path: str | os.PathLike) -> np.ndarray:
    """Archivo .GPS de pulseEKKO → (n, 4): traza (base 0), lon, lat, elev."""
    rows, trace = [], None
    with open(path, encoding="latin-1", errors="replace") as f:
        for line in f:
            m = _TRACE_RE.search(line)
            if m:
                trace = int(m.group(1)) - 1
                continue
            if trace is not None and "GGA" in line:
                g = parse_gga(line.strip()[line.strip().find("$"):])
                if g is not None:
                    rows.append((trace, *g))
                trace = None
    return np.array(rows, dtype=np.float64).reshape(-1, 4)


def parse_mala_cor(path: str | os.PathLike) -> np.ndarray:
    """Archivo .COR de MALÅ → (n, 4): traza (base 0), lon, lat, elev."""
    rows = []
    with open(path, encoding="latin-1", errors="replace") as f:
        for line in f:
            p = line.replace(",", ".").split()
            if len(p) < 7:
                continue
            try:
                trace = int(float(p[0])) - 1
                lat = float(p[3]) * (-1 if p[4].upper().startswith("S") else 1)
                lon = float(p[5]) * (-1 if p[6].upper().startswith("W") else 1)
                elev = float(p[7]) if len(p) > 7 else np.nan
            except (ValueError, IndexError):
                continue
            rows.append((trace, lon, lat, elev))
    return np.array(rows, dtype=np.float64).reshape(-1, 4)


def actual_name(path: str) -> str | None:
    """Ruta con el nombre tal como está en la carpeta (sin depender de mayúsculas), o None si no existe.

    En macOS el sistema de archivos no distingue mayúsculas: ``L1.dt1`` «existe» aunque el archivo se
    llame ``L1.DT1``; se devuelve el nombre real para mostrarlo bien.
    """
    folder = os.path.dirname(path) or "."
    target = os.path.basename(path).lower()
    try:
        for name in os.listdir(folder):
            if name.lower() == target:
                return os.path.join(os.path.dirname(path), name)
    except OSError:
        return None
    return None


def find_companion(path: str, exts: tuple[str, ...]) -> str | None:
    base, _ = os.path.splitext(path)
    for e in exts:
        found = actual_name(base + e)
        if found:
            return found
    return None
