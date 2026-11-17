"""Apilamiento horizontal de trazas (stacking)."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.ndimage import uniform_filter1d

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register
from softradar.processing.traces import block_mean


def running_mean(data: np.ndarray, n: int) -> np.ndarray:
    """Promedio móvil centrado de ``n`` trazas (conserva el número de trazas)."""
    n = int(min(max(1, n), data.shape[1]))
    if n == 1:
        return data
    return uniform_filter1d(data, size=n, axis=1, mode="nearest")


def _run(rg: Radargram, p: dict[str, Any]) -> Radargram:
    n = p["n_traces"]
    if p["mode"] == "block":
        return block_mean(rg, n)
    return rg.replace(data=running_mean(rg.data, n).astype(np.float32))


register(
    StepDef(
        id="stack",
        name="Apilamiento de trazas",
        category="Trazas y distancia",
        what=(
            "Promedia trazas vecinas. El ruido aleatorio disminuye en proporción a √N mientras la "
            "señal coherente se conserva. «Por bloques» reduce el número de trazas (N → 1); "
            "«Móvil» suaviza sin cambiar el número de trazas."
        ),
        when=(
            "Con datos ruidosos o muy densos (muchas trazas por metro), o para aligerar perfiles "
            "largos antes de exportar. Evitarlo si se buscan objetos pequeños: N grande borra las "
            "ramas de las hipérbolas (el ancho del bloque debe ser menor que el de la hipérbola)."
        ),
        params=(
            ParamSpec(
                "mode", "Modo", "choice", "block",
                choices=(
                    ("block", "Por bloques (reduce trazas)"),
                    ("running", "Móvil (conserva trazas)"),
                ),
                typical="Por bloques",
                tooltip="Por bloques: cada N trazas se reemplazan por su promedio (la distancia "
                "entre trazas se multiplica por N). Móvil: cada traza es el promedio de N vecinas.",
            ),
            ParamSpec(
                "n_traces", "Trazas por promedio", "int", 4, unit="trazas",
                minimum=2, maximum=500, step=1, typical="2 – 10 trazas",
                tooltip="Número de trazas promediadas (N). El ruido aleatorio baja √N veces: "
                "N = 4 lo reduce a la mitad.",
            ),
        ),
        func=_run,
        depth_ok=True,
    )
)
