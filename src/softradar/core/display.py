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


@dataclass
class DisplaySettings:
    colormap: str = "Gris"
    clip_pct: float = 99.0        # percentil de |amplitud| que satura el color
    gain_display: float = 1.0     # contraste adicional (solo visual)
    show_depth: bool = True       # eje derecho de profundidad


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
