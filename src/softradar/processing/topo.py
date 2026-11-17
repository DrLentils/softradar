"""Corrección topográfica (estática): lleva todas las trazas a una cota de referencia común."""

from __future__ import annotations

from typing import Any

import numpy as np

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register


def trace_elevations(rg: Radargram, source: str, table: list[list[float]]) -> np.ndarray:
    if source == "table":
        pts = np.asarray(table, dtype=np.float64)
        return np.interp(np.asarray(rg.x_m, dtype=np.float64), pts[:, 0], pts[:, 1])
    if rg.gps is not None and np.all(np.isfinite(rg.gps.elev_m)):
        return np.asarray(rg.gps.elev_m, dtype=np.float64)
    topo = rg.header.get("topography_m")
    if topo is not None and len(topo) == rg.n_traces and np.any(np.asarray(topo) != 0):
        return np.asarray(topo, dtype=np.float64)
    raise ValueError("El perfil no tiene elevaciones (GPS, topografía del archivo o georreferenciación con "
                     "elevación): use el modo «Tabla de topografía».")


def static_shift(data: np.ndarray, y0: float, dy: float, shifts: np.ndarray) -> tuple[np.ndarray, float]:
    """Desplaza cada traza hacia abajo ``shifts`` (en unidades del eje). Devuelve (datos, nuevo y0)."""
    ns, ntr = data.shape
    smin, smax = float(shifts.min()), float(shifts.max())
    n_out = ns + int(np.ceil((smax - smin) / dy)) + 1
    y_new0 = y0 + smin
    y_out = y_new0 + np.arange(n_out) * dy
    y_in = y0 + np.arange(ns) * dy
    out = np.zeros((n_out, ntr), dtype=np.float32)
    for i in range(ntr):
        out[:, i] = np.interp(y_out - shifts[i], y_in, data[:, i], left=0.0, right=0.0)
    return out, y_new0


def _run(rg: Radargram, p: dict[str, Any]) -> Radargram:
    elev = trace_elevations(rg, p["source"], p["table"])
    datum = float(elev.max()) if p["datum"] == "max" else float(p["datum_m"])
    dz = datum - elev  # cuánto más abajo de la referencia está el terreno en cada traza
    if rg.is_depth:
        out, y0 = static_shift(rg.data, rg.z0_m, rg.dz_m, dz)
        return rg.replace(data=out, z0_m=y0, datum_m=datum)
    v = p["v_m_ns"]
    out, y0 = static_shift(rg.data, rg.t0_ns, rg.dt_ns, 2.0 * dz / v)
    return rg.replace(data=out, t0_ns=y0, datum_m=datum, v_m_ns=v)


register(
    StepDef(
        id="topo_correction",
        name="Corrección topográfica",
        category="Correcciones básicas",
        what=(
            "Desplaza cada traza según la elevación del terreno para que todas queden referidas a una "
            "misma cota: las capas se ven con su geometría real (no paralelas a la superficie). En "
            "tiempo usa la velocidad indicada (Δt = 2·Δz/v); en profundidad, el desnivel directamente."
        ),
        when=(
            "En terrenos con pendiente o irregulares, con elevaciones de GPS/RTK, de la topografía del "
            "archivo o de una tabla levantada en campo. Aplíquela después del tiempo cero y antes de "
            "la migración; con conversión a profundidad, después de esta da una sección en cotas."
        ),
        params=(
            ParamSpec("source", "Elevaciones", "choice", "gps",
                      choices=(("gps", "Del archivo (GPS, topografía o georreferenciación)"),
                               ("table", "Tabla de topografía (distancia, cota)")),
                      typical="Del archivo", tooltip="Origen de la elevación del terreno en cada traza."),
            ParamSpec("table", "Tabla de topografía", "points", [[0.0, 100.0], [10.0, 100.0]], unit="m, m",
                      editor="table", columns=("Distancia (m)", "Cota del terreno (m)"), point_decimals=(2, 3),
                      typical="Puntos de nivelación sobre el perfil",
                      tooltip="Cota del terreno en puntos del perfil; entre ellos se interpola linealmente.",
                      visible_if=("source", ("table",))),
            ParamSpec("datum", "Cota de referencia", "choice", "max",
                      choices=(("max", "Cota máxima del perfil"), ("value", "Valor fijo")),
                      typical="Cota máxima", tooltip="Cota que pasa a ser el tiempo/profundidad cero."),
            ParamSpec("datum_m", "Cota fija", "float", 0.0, unit="m", minimum=-1000.0, maximum=9000.0, step=1.0,
                      decimals=2, typical="Cota del proyecto",
                      tooltip="Úsela para comparar varios perfiles con la misma referencia.",
                      visible_if=("datum", ("value",))),
            ParamSpec("v_m_ns", "Velocidad", "float", 0.1, unit="m/ns", minimum=0.01, maximum=0.2998, step=0.002,
                      decimals=4, typical="Velocidad del suelo superficial",
                      tooltip="Convierte el desnivel en tiempo (solo en dominio de tiempo)."),
        ),
        func=_run,
        suggest=lambda rg: {"v_m_ns": round(float(rg.v_m_ns), 4)},
        depth_ok=True,
    )
)
