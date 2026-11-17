"""Operaciones sobre el eje de trazas que mantienen coherentes posiciones, marcas y GPS.

Todo paso que cambie el número u orden de trazas (apilamiento, remuestreo de distancia,
recorte, inversión) debe pasar por aquí para que ``x_m``, ``marks`` y ``gps`` sigan
correspondiendo a las columnas de ``data``.
"""

from __future__ import annotations

import numpy as np

from softradar.core.model import GpsTrack, Radargram


def _gps_take(gps: GpsTrack | None, idx: np.ndarray) -> GpsTrack | None:
    if gps is None:
        return None
    return GpsTrack(lon=gps.lon[idx], lat=gps.lat[idx], elev_m=gps.elev_m[idx])


def _gps_interp(gps: GpsTrack | None, frac_idx: np.ndarray) -> GpsTrack | None:
    if gps is None:
        return None
    base = np.arange(len(gps.lon), dtype=np.float64)
    return GpsTrack(
        lon=np.interp(frac_idx, base, gps.lon),
        lat=np.interp(frac_idx, base, gps.lat),
        elev_m=np.interp(frac_idx, base, gps.elev_m),
    )


def _map_marks(marks: np.ndarray, new_pos_of_old: np.ndarray, n_new: int) -> np.ndarray:
    """Nueva posición (índice) de cada marca; se descartan las que quedan fuera y los duplicados."""
    if len(marks) == 0:
        return np.zeros(0, dtype=np.int64)
    pos = np.rint(new_pos_of_old[np.asarray(marks, dtype=np.int64)]).astype(np.int64)
    pos = pos[(pos >= 0) & (pos < n_new)]
    return np.unique(pos)


def take_traces(rg: Radargram, idx: np.ndarray) -> Radargram:
    """Subconjunto (o reordenamiento) de trazas por índice."""
    idx = np.asarray(idx, dtype=np.int64)
    if idx.size == 0:
        raise ValueError("La operación dejaría el perfil sin trazas.")
    new_pos = np.full(rg.n_traces, -1.0)
    new_pos[idx] = np.arange(idx.size)
    marks = _map_marks(rg.marks, new_pos, idx.size)
    return rg.replace(
        data=np.ascontiguousarray(rg.data[:, idx]),
        x_m=np.asarray(rg.x_m, dtype=np.float64)[idx],
        marks=marks,
        gps=_gps_take(rg.gps, idx),
    )


def resample_to_positions(rg: Radargram, x_traces: np.ndarray, new_x: np.ndarray) -> Radargram:
    """Interpola linealmente las trazas, ubicadas en ``x_traces``, a las posiciones ``new_x``.

    ``x_traces`` debe ser creciente (estrictamente) y tener una posición por traza.
    """
    x_traces = np.asarray(x_traces, dtype=np.float64)
    new_x = np.asarray(new_x, dtype=np.float64)
    if np.any(np.diff(x_traces) <= 0):
        raise ValueError("Las posiciones de las trazas deben ser crecientes para remuestrear.")
    if new_x.size < 2:
        raise ValueError("El remuestreo dejaría menos de 2 trazas; reduzca el espaciamiento.")
    frac = np.interp(new_x, x_traces, np.arange(rg.n_traces, dtype=np.float64))
    i0 = np.clip(np.floor(frac).astype(np.int64), 0, rg.n_traces - 2)
    w = (frac - i0).astype(np.float32)
    data = rg.data[:, i0] * (1.0 - w) + rg.data[:, i0 + 1] * w
    # posición (fraccional) de cada traza original en el nuevo eje
    new_idx_of_old = np.interp(x_traces, new_x, np.arange(new_x.size, dtype=np.float64),
                               left=-1.0, right=float(new_x.size))
    return rg.replace(
        data=np.ascontiguousarray(data, dtype=np.float32),
        x_m=new_x,
        marks=_map_marks(rg.marks, new_idx_of_old, new_x.size),
        gps=_gps_interp(rg.gps, frac),
    )


def block_mean(rg: Radargram, n: int) -> Radargram:
    """Promedia bloques consecutivos de ``n`` trazas (el último bloque puede ser incompleto)."""
    n = int(max(1, n))
    if n == 1:
        return rg
    starts = np.arange(0, rg.n_traces, n)
    counts = np.diff(np.append(starts, rg.n_traces)).astype(np.float64)
    data = np.add.reduceat(rg.data.astype(np.float64), starts, axis=1) / counts
    x = np.add.reduceat(np.asarray(rg.x_m, dtype=np.float64), starts) / counts
    new_pos = np.arange(rg.n_traces) // n
    gps = None
    if rg.gps is not None:
        g = rg.gps
        gps = GpsTrack(*(np.add.reduceat(a, starts) / counts for a in (g.lon, g.lat, g.elev_m)))
    return rg.replace(
        data=data.astype(np.float32),
        x_m=x,
        marks=_map_marks(rg.marks, new_pos.astype(np.float64), starts.size),
        gps=gps,
    )
