"""Lector de archivos GPS GSSI .DZG (NMEA con líneas $GSSIS de número de traza).

Formato: cada bloque empieza con ``$GSSIS,<n_traza>,<tiempo>`` seguido de sentencias NMEA
(se usan GGA). Se asocia cada posición a la traza indicada y se interpola para las demás.
"""

from __future__ import annotations

import os

import numpy as np

from softradar.core.model import GpsTrack
from softradar.io.gps import parse_gga, track_from_points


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
            elif tag.endswith("GGA") and scan is not None:
                g = parse_gga(line)
                if g is None:
                    continue
                rows.append((scan, *g))
                scan = None
    return np.array(rows, dtype=np.float64).reshape(-1, 4)


def gps_track_for(path: str | os.PathLike, n_traces: int) -> GpsTrack | None:
    """Interpola las posiciones GPS a cada traza (extrapolación constante en los extremos)."""
    return track_from_points(parse_dzg(path), n_traces)
