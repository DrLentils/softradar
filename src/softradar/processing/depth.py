"""Conversión de tiempo a profundidad con velocidad constante o modelo de capas."""

from __future__ import annotations

from typing import Any

import numpy as np

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register


def depth_of_time(t_ns: np.ndarray, layers: list[list[float]]) -> np.ndarray:
    """Profundidad (m) para tiempos dobles ``t_ns`` ≥ 0 con velocidades de intervalo.

    ``layers``: filas (tiempo de techo en ns, velocidad en m/ns), ordenadas; la primera capa
    empieza en t = 0 aunque su techo indique otro valor.
    """
    tops = np.array([max(0.0, float(t)) for t, _ in layers])
    vels = np.array([float(v) for _, v in layers])
    tops[0] = 0.0
    t = np.clip(np.asarray(t_ns, dtype=np.float64), 0, None)
    # profundidad acumulada en el techo de cada capa
    z_tops = np.concatenate([[0.0], np.cumsum(vels[:-1] * np.diff(tops) / 2.0)])
    k = np.clip(np.searchsorted(tops, t, side="right") - 1, 0, len(tops) - 1)
    return z_tops[k] + vels[k] * (t - tops[k]) / 2.0


def depth_convert(rg: Radargram, layers: list[list[float]], dz_m: float, z_max_m: float = 0.0) -> Radargram:
    t = rg.t_ns
    keep = t >= 0
    if keep.sum() < 2:
        raise ValueError("No hay muestras después del tiempo cero; corrija el tiempo cero primero.")
    t_pos = t[keep]
    z_of_t = depth_of_time(t_pos, layers)
    z_end = float(z_of_t[-1]) if z_max_m <= 0 else min(float(z_of_t[-1]), z_max_m)
    nz = int(np.floor(z_end / dz_m + 1e-9)) + 1
    if nz < 2:
        raise ValueError("El paso en profundidad es mayor que la profundidad total.")
    z = np.arange(nz) * dz_m
    # tiempo (en índice fraccional de muestra) de cada profundidad: z(t) es creciente
    frac = np.interp(z, z_of_t, np.arange(t_pos.size, dtype=np.float64))
    i0 = np.clip(np.floor(frac).astype(np.int64), 0, t_pos.size - 2)
    w = (frac - i0)[:, None].astype(np.float32)
    d = rg.data[keep]
    data = d[i0] * (1 - w) + d[i0 + 1] * w
    v_mean = 2.0 * z_end / max(float(np.interp(z_end, z_of_t, t_pos)), 1e-9)
    return rg.replace(data=np.ascontiguousarray(data, dtype=np.float32), domain="depth",
                      z0_m=0.0, dz_m=float(dz_m), v_m_ns=float(v_mean))


def _run(rg: Radargram, p: dict[str, Any]) -> Radargram:
    layers = [[0.0, p["v_m_ns"]]] if p["mode"] == "constant" else p["layers"]
    return depth_convert(rg, layers, p["dz_m"], p["z_max_m"])


def _suggest(rg: Radargram) -> dict[str, Any]:
    v = float(rg.v_m_ns)
    tmax = float(rg.t_ns[-1]) if not rg.is_depth else 100.0
    return {
        "v_m_ns": round(v, 4),
        "dz_m": round(max(0.001, v * rg.dt_ns / 2.0), 4),
        "layers": [[0.0, round(v, 4)], [round(tmax / 2, 1), round(v, 4)]],
    }


register(
    StepDef(
        id="depth_conversion",
        name="Conversión a profundidad",
        category="Migración",
        what=(
            "Cambia el eje vertical de tiempo doble de viaje a profundidad (m) con una velocidad "
            "constante o con un modelo de capas (velocidades de intervalo). Con capas, el radargrama "
            "se estira o comprime en cada intervalo según su velocidad."
        ),
        when=(
            "Al final del flujo, para presentar secciones en profundidad (planos, informes). Con "
            "velocidad constante equivale al eje derecho de profundidad; use capas cuando haya "
            "contrastes fuertes (p. ej. relleno seco sobre arcilla saturada). Después de este paso "
            "solo se admiten pasos de trazas (apilamiento, distancia)."
        ),
        params=(
            ParamSpec(
                "mode", "Modelo de velocidad", "choice", "constant",
                choices=(("constant", "Velocidad constante"), ("layers", "Capas (velocidades de intervalo)")),
                typical="Constante", tooltip="Constante: una velocidad para todo el perfil. Capas: "
                "tabla de tiempos de techo y velocidades de intervalo.",
            ),
            ParamSpec(
                "v_m_ns", "Velocidad", "float", 0.1, unit="m/ns", minimum=0.01, maximum=0.2998, step=0.002,
                decimals=4, typical="Medida con hipérbolas",
                tooltip="Velocidad media del medio (z = v·t/2).",
                visible_if=("mode", ("constant",)),
            ),
            ParamSpec(
                "layers", "Capas", "points", [[0.0, 0.1], [50.0, 0.08]], unit="ns, m/ns",
                typical="Una fila por capa", editor="table",
                columns=("Techo de la capa (ns)", "Velocidad de intervalo (m/ns)"),
                point_decimals=(1, 4), min_points=1,
                tooltip="Cada fila: tiempo doble de viaje del techo de la capa y su velocidad de "
                "intervalo. La primera capa empieza en t = 0. Use velocidades medidas con hipérbolas "
                "de cada intervalo.",
                visible_if=("mode", ("layers",)),
            ),
            ParamSpec(
                "dz_m", "Paso en profundidad", "float", 0.005, unit="m", minimum=0.0005, maximum=1.0,
                step=0.001, decimals=4, typical="≈ v·Δt/2 (no perder resolución)",
                tooltip="Separación vertical de las muestras de salida.",
            ),
            ParamSpec(
                "z_max_m", "Profundidad máxima", "float", 0.0, unit="m", minimum=0.0, maximum=1000.0,
                step=0.5, decimals=2, typical="0 = toda la sección",
                tooltip="Recorta la sección en esta profundidad. 0 = hasta el final de los datos.",
            ),
        ),
        func=_run,
        suggest=_suggest,
    )
)
