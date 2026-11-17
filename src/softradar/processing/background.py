"""Remoción de fondo (background removal)."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.ndimage import uniform_filter1d

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register


def background_removal(
    data: np.ndarray, mode: str = "global_mean", n_traces: int = 101, start_sample: int = 0
) -> np.ndarray:
    """Resta la traza promedio (global o de una ventana móvil de N trazas)."""
    out = data.copy()
    sub = data[start_sample:]
    if mode == "global_mean":
        bg = sub.mean(axis=1, keepdims=True)
    elif mode == "global_median":
        bg = np.median(sub, axis=1, keepdims=True)
    elif mode == "window":
        n = int(min(max(3, n_traces), data.shape[1]))
        bg = uniform_filter1d(sub, size=n, axis=1, mode="reflect")
    else:
        raise ValueError(mode)
    out[start_sample:] = sub - bg
    return out


def _run(rg: Radargram, p: dict[str, Any]) -> Radargram:
    start = int(np.clip(np.ceil((p["t_start_ns"] - rg.t0_ns) / rg.dt_ns), 0, rg.n_samples - 1))
    out = background_removal(rg.data, p["mode"], p["n_traces"], start)
    return rg.replace(data=out.astype(np.float32))


register(
    StepDef(
        id="background",
        name="Remoción de fondo",
        category="Correcciones básicas",
        what=(
            "Resta a cada traza la traza promedio (de todo el perfil o de una ventana móvil de N "
            "trazas). Elimina el bandeo horizontal: onda directa, reverberaciones de la antena y ruido coherente."
        ),
        when=(
            "Para resaltar reflectores puntuales (tuberías, varillas, hipérbolas). Precaución: también "
            "borra capas horizontales reales y continuas; en estratigrafía use ventana amplia o no la aplique."
        ),
        params=(
            ParamSpec(
                "mode", "Modo", "choice", "global_mean",
                choices=(
                    ("global_mean", "Global (traza media)"),
                    ("global_median", "Global (traza mediana, robusta)"),
                    ("window", "Ventana móvil de N trazas"),
                ),
                typical="Global",
                tooltip="Global: un solo fondo para todo el perfil. Ventana: fondo local, conserva "
                "mejor capas inclinadas y cambios graduales.",
            ),
            ParamSpec(
                "n_traces", "Ancho de ventana", "int", 101, unit="trazas",
                minimum=3, maximum=100000, step=10, typical="50 – 500 trazas",
                tooltip="Número de trazas promediadas a cada lado y centradas en la traza actual. "
                "Debe ser mucho mayor que el ancho de las hipérbolas que se quieren conservar.",
                visible_if=("mode", ("window",)),
            ),
            ParamSpec(
                "t_start_ns", "Aplicar desde", "float", 0.0, unit="ns",
                minimum=-1000.0, maximum=10000.0, step=1.0, decimals=1, typical="0 ns",
                tooltip="Tiempo a partir del cual se aplica. Por encima se conserva la señal original "
                "(útil para no borrar la onda directa usada como referencia).",
            ),
        ),
        func=_run,
    )
)
