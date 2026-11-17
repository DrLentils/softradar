"""Parámetros de visualización comunes a la pantalla y a las figuras exportadas (sin Qt)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Etiqueta visible → nombre de mapa de color de matplotlib
COLORMAPS: dict[str, str] = {
    "Gris": "gray",
    "Gris invertido": "gray_r",
    "Sísmica (azul-blanco-rojo)": "seismic",
    "Rojo-Azul": "RdBu_r",
    "Bronce": "copper",
    "Viridis": "viridis",
    "Magma": "magma",
}


# Modo de presentación: valor interno → etiqueta visible
VIEW_MODES: dict[str, str] = {
    "image": "Imagen",
    "wiggle": "Trazas (wiggle)",
    "both": "Imagen + trazas",
}


@dataclass
class DisplaySettings:
    colormap: str = "Gris"
    clip_pct: float = 99.0        # percentil de |amplitud| que satura el color
    gain_display: float = 1.0     # contraste adicional (solo visual)
    show_depth: bool = True       # eje derecho de profundidad
    view_mode: str = "image"      # image | wiggle | both
    wiggle_max_traces: int = 150  # máximo de trazas dibujadas en wiggle (se diezma el resto)


def wiggle_indices(i0: int, i1: int, max_traces: int) -> np.ndarray:
    """Índices de traza a dibujar en [i0, i1): todos si caben, si no, uno de cada k."""
    i0, i1 = max(0, int(i0)), max(int(i0) + 1, int(i1))
    step = max(1, int(np.ceil((i1 - i0) / max(1, max_traces))))
    return np.arange(i0, i1, step)


def wiggle_offsets(data: np.ndarray, idx: np.ndarray, lim: float, spacing: float) -> np.ndarray:
    """Desplazamiento horizontal (en unidades de distancia) de cada muestra de las trazas ``idx``.

    La amplitud de recorte (``lim``) equivale a una separación entre trazas dibujadas; se limita
    a ±1,5 separaciones para que las trazas saturadas no tapen a sus vecinas.
    """
    a = data[:, idx].astype(np.float64) / (lim if lim > 0 else 1.0)
    return np.clip(a, -1.5, 1.5) * spacing


def clip_limits(
    data: np.ndarray, clip_pct: float, gain: float = 1.0, max_samples: int = 2_000_000
) -> tuple[float, float]:
    """Límites simétricos ±percentil(|data|), estimados sobre una submuestra para ser rápidos."""
    flat = data.ravel()
    if flat.size > max_samples:
        flat = flat[:: flat.size // max_samples + 1]
    lim = float(np.percentile(np.abs(flat), np.clip(clip_pct, 50.0, 100.0)))
    lim = lim / max(gain, 1e-6) if lim > 0 else 1.0
    return -lim, lim


def nice_length(total: float) -> float:
    """Longitud «redonda» para barra de escala (~1/5 del total)."""
    if total <= 0:
        return 1.0
    target = total / 5.0
    exp = np.floor(np.log10(target))
    for m in (1, 2, 5, 10):
        if m * 10**exp >= target:
            return float(m * 10**exp)
    return float(10 ** (exp + 1))
