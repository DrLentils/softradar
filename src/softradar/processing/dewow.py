"""Dewow / remoción de DC."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.ndimage import uniform_filter1d

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register


def dewow(data: np.ndarray, dt_ns: float, window_ns: float) -> np.ndarray:
    """Resta a cada traza su media móvil de ancho ``window_ns`` (filtro pasaaltos suave)."""
    n = max(3, int(round(window_ns / dt_ns)))
    if n >= data.shape[0]:
        return data - data.mean(axis=0, keepdims=True)
    return data - uniform_filter1d(data, size=n, axis=0, mode="nearest")


def remove_dc(data: np.ndarray) -> np.ndarray:
    return data - data.mean(axis=0, keepdims=True)


def _run(rg: Radargram, p: dict[str, Any]) -> Radargram:
    if p["mode"] == "dc":
        out = remove_dc(rg.data)
    else:
        out = dewow(rg.data, rg.dt_ns, p["window_ns"])
    return rg.replace(data=out.astype(np.float32))


def _suggest(rg: Radargram) -> dict[str, Any]:
    if rg.antenna_mhz:
        return {"window_ns": 1000.0 / rg.antenna_mhz}  # un período de la frecuencia central
    return {}


register(
    StepDef(
        id="dewow",
        name="Dewow / remoción DC",
        category="Correcciones básicas",
        what=(
            "Elimina la componente de baja frecuencia (DC/«wow») que aparece por saturación del "
            "receptor y por la cercanía de la onda directa, restando a cada traza su media móvil."
        ),
        when=(
            "Casi siempre, antes de aplicar ganancias: sin dewow, la deriva de baja frecuencia se "
            "amplifica y oscurece el radargrama. «Solo DC» si únicamente hay un desplazamiento constante."
        ),
        params=(
            ParamSpec(
                "mode", "Modo", "choice", "wow",
                choices=(("wow", "Dewow (media móvil)"), ("dc", "Solo remoción DC (media de la traza)")),
                typical="Dewow", tooltip="Media móvil (dewow) o media de toda la traza (DC).",
            ),
            ParamSpec(
                "window_ns", "Ventana", "float", 5.0, unit="ns",
                minimum=0.1, maximum=500.0, step=0.5, decimals=2,
                typical="1 – 2 veces el período de la antena (400 MHz → 2,5 – 5 ns)",
                tooltip="Ancho de la ventana móvil en nanosegundos. Período = 1000 / f(MHz). "
                "Ventana muy corta elimina señal útil; muy larga deja el «wow».",
                visible_if=("mode", ("wow",)),
            ),
        ),
        func=_run,
        suggest=_suggest,
    )
)
