"""Georreferenciación manual de un perfil recto (sin GPS): coordenadas de inicio y fin.

Cada traza se ubica sobre la recta inicio → fin a la distancia que indica su ``x_m`` desde la
primera traza (si el perfil es más largo o más corto que la recta, se extrapola o se queda
antes del fin; ``length_mismatch`` lo informa). Sin Qt.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from softradar.core.model import GpsTrack, Radargram
from softradar.export.crs import from_crs, to_crs


@dataclass(frozen=True)
class LineGeoref:
    crs: str                 # ctm12 | utm | wgs84 (clave de export.crs)
    x1: float                # inicio (E o lon)
    y1: float                # inicio (N o lat)
    x2: float                # fin
    y2: float
    elev1_m: float = float("nan")
    elev2_m: float = float("nan")
    epsg: int = 0            # EPSG concreto (UTM) — 0 = el de ``crs``

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> LineGeoref:
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


def _projected(g: LineGeoref) -> tuple[np.ndarray, np.ndarray, int]:
    """Extremos en un sistema métrico (CTM12 si vienen en WGS84)."""
    if g.crs == "wgs84":
        e, n, epsg, _ = to_crs(np.array([g.x1, g.x2]), np.array([g.y1, g.y2]), "ctm12")
        return e, n, epsg
    epsg = g.epsg or (9377 if g.crs == "ctm12" else 0)
    if not epsg:
        raise ValueError("Indique la zona UTM (EPSG) del inicio y fin del perfil.")
    return np.array([g.x1, g.x2]), np.array([g.y1, g.y2]), epsg


def line_length_m(g: LineGeoref) -> float:
    e, n, _ = _projected(g)
    return float(np.hypot(e[1] - e[0], n[1] - n[0]))


def track_from_line(rg: Radargram, g: LineGeoref) -> GpsTrack:
    e, n, epsg = _projected(g)
    length = float(np.hypot(e[1] - e[0], n[1] - n[0]))
    if length <= 0:
        raise ValueError("El inicio y el fin del perfil coinciden.")
    if not rg.distance_calibrated:
        raise ValueError("Calibre la distancia (trazas por metro) antes de georreferenciar el perfil.")
    s = np.asarray(rg.x_m, dtype=np.float64) - float(rg.x_m[0])
    ux, uy = (e[1] - e[0]) / length, (n[1] - n[0]) / length
    ee, nn = e[0] + s * ux, n[0] + s * uy
    lon, lat = from_crs(ee, nn, epsg)
    if np.isfinite(g.elev1_m) and np.isfinite(g.elev2_m):
        elev = g.elev1_m + (g.elev2_m - g.elev1_m) * s / length
    elif np.isfinite(g.elev1_m):
        elev = np.full(s.size, g.elev1_m)
    else:
        elev = np.full(s.size, np.nan)
    return GpsTrack(lon=np.asarray(lon), lat=np.asarray(lat), elev_m=np.asarray(elev, dtype=np.float64))


def length_mismatch(rg: Radargram, g: LineGeoref) -> float:
    """(longitud del perfil − longitud de la recta) / longitud de la recta."""
    L = line_length_m(g)
    prof = float(rg.x_m[-1] - rg.x_m[0])
    return (prof - L) / L
