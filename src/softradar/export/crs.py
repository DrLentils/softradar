"""Sistemas de coordenadas de exportación: CTM12 (EPSG:9377), WGS84 (EPSG:4326) y UTM automático.

Transformaciones con ``pyproj.Transformer`` (``always_xy=True``: siempre lon/E primero). Sin Qt.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
from pyproj import CRS, Transformer

CTM12 = 9377
WGS84 = 4326

CRS_CHOICES: dict[str, str] = {
    "ctm12": "Origen Nacional CTM12 – MAGNA-SIRGAS (EPSG:9377)",
    "wgs84": "WGS84 geográficas (EPSG:4326, grados decimales)",
    "utm": "UTM WGS84 (zona automática)",
}


def utm_epsg(lon: float, lat: float) -> int:
    """EPSG de la zona UTM WGS84 que contiene el punto (326xx norte, 327xx sur)."""
    zone = int(np.floor((float(lon) + 180.0) / 6.0)) % 60 + 1
    return (32600 if float(lat) >= 0 else 32700) + zone


def resolve_epsg(choice: str, lon_ref: float | None = None, lat_ref: float | None = None) -> int:
    if choice == "ctm12":
        return CTM12
    if choice == "wgs84":
        return WGS84
    if choice == "utm":
        if lon_ref is None or lat_ref is None:
            raise ValueError("Para UTM se necesita una posición de referencia (zona automática).")
        return utm_epsg(lon_ref, lat_ref)
    raise ValueError(f"Sistema de coordenadas desconocido: {choice}")


@lru_cache(maxsize=32)
def _transformer(src: int, dst: int) -> Transformer:
    return Transformer.from_crs(src, dst, always_xy=True)


def crs_name(epsg: int) -> str:
    if epsg == CTM12:
        return "MAGNA-SIRGAS / Origen Nacional (CTM12, EPSG:9377)"
    if epsg == WGS84:
        return "WGS84 (EPSG:4326)"
    try:
        return f"{CRS.from_epsg(epsg).name} (EPSG:{epsg})"
    except Exception:  # noqa: BLE001
        return f"EPSG:{epsg}"


def axis_names(epsg: int) -> tuple[str, str]:
    return ("Longitud", "Latitud") if epsg == WGS84 else ("Este (m)", "Norte (m)")


def to_crs(lon, lat, choice: str) -> tuple[np.ndarray, np.ndarray, int, str]:
    """WGS84 → sistema elegido. Devuelve (x, y, epsg, nombre)."""
    lon = np.atleast_1d(np.asarray(lon, dtype=np.float64))
    lat = np.atleast_1d(np.asarray(lat, dtype=np.float64))
    epsg = resolve_epsg(choice, float(np.nanmean(lon)), float(np.nanmean(lat)))
    if epsg == WGS84:
        return lon.copy(), lat.copy(), epsg, crs_name(epsg)
    x, y = _transformer(WGS84, epsg).transform(lon, lat)
    return np.asarray(x), np.asarray(y), epsg, crs_name(epsg)


def from_crs(x, y, epsg: int) -> tuple[np.ndarray, np.ndarray]:
    """Sistema ``epsg`` → WGS84 (lon, lat)."""
    x = np.atleast_1d(np.asarray(x, dtype=np.float64))
    y = np.atleast_1d(np.asarray(y, dtype=np.float64))
    if epsg == WGS84:
        return x.copy(), y.copy()
    lon, lat = _transformer(epsg, WGS84).transform(x, y)
    return np.asarray(lon), np.asarray(lat)
