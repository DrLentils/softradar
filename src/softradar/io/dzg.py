"""Lector de archivos GPS GSSI .DZG (NMEA con líneas $GSSIS de número de traza).

Formato: cada bloque empieza con ``$GSSIS,<n_traza>,<tiempo>`` seguido de sentencias NMEA
(se usan GGA). Se asocia cada posición a la traza indicada y se interpola para las demás.
"""

from __future__ import annotations

import os

import numpy as np

from softradar.core.model import GpsTrack


def _nmea_coord(value: str, hemi: str) -> float:
    """ddmm.mmmm / dddmm.mmmm → grados decimales."""
    if not value:
        raise ValueError
    dot = value.index(".") if "." in value else len(value)
    deg = float(value[: dot - 2])
    minutes = float(value[dot - 2 :])
    out = deg + minutes / 60.0
    return -out if hemi in ("S", "W") else out


def parse_dzg(path: str | os.PathLike) -> np.ndarray:
    """Devuelve un arreglo (n, 4): traza, longitud, latitud, elevación (m)."""
    rows = []
    scan = None
    with open(path, encoding="latin-1", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line.startswith("$"):
                continue
            body = line.split("*", 1)[0]
            parts = body.split(",")
            tag = parts[0]
            if tag == "$GSSIS" and len(parts) > 1:
                try:
                    scan = int(float(parts[1]))
                except ValueError:
                    scan = None
            elif tag.endswith("GGA") and scan is not None and len(parts) > 9:
                try:
                    if parts[6] in ("", "0"):
                        continue  # sin solución GPS
                    lat = _nmea_coord(parts[2], parts[3])
                    lon = _nmea_coord(parts[4], parts[5])
                    elev = float(parts[9]) if parts[9] else np.nan
                except (ValueError, IndexError):
                    continue
                rows.append((scan, lon, lat, elev))
                scan = None
    return np.array(rows, dtype=np.float64).reshape(-1, 4)


def gps_track_for(path: str | os.PathLike, n_traces: int) -> GpsTrack | None:
    """Interpola las posiciones GPS a cada traza (extrapolación constante en los extremos)."""
    pts = parse_dzg(path)
    if len(pts) < 2:
        return None
    order = np.argsort(pts[:, 0])
    pts = pts[order]
    _, uniq = np.unique(pts[:, 0], return_index=True)
    pts = pts[uniq]
    tr = np.arange(n_traces, dtype=np.float64)
    lon = np.interp(tr, pts[:, 0], pts[:, 1])
    lat = np.interp(tr, pts[:, 0], pts[:, 2])
    elev_src = pts[:, 3]
    if np.all(np.isnan(elev_src)):
        elev = np.full(n_traces, np.nan)
    else:
        ok = ~np.isnan(elev_src)
        elev = np.interp(tr, pts[ok, 0], elev_src[ok])
    return GpsTrack(lon=lon, lat=lat, elev_m=elev)
