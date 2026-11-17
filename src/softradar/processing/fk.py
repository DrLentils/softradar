"""Filtro F-K (frecuencia–número de onda): elimina eventos según su pendiente aparente."""

from __future__ import annotations

from typing import Any

import numpy as np

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register


def _next_pow2(n: int) -> int:
    return 1 << int(np.ceil(np.log2(max(2, n))))


def fk_mask(nt: int, nx: int, dt_ns: float, dx_m: float, mode: str, v_m_ns: float, k_cut: float,
            taper: float) -> np.ndarray:
    """Máscara 0–1 en el plano (ω, kx) (orden de numpy.fft)."""
    f = np.fft.fftfreq(nt, dt_ns)[:, None]          # GHz (ciclos/ns)
    k = np.fft.fftfreq(nx, dx_m)[None, :]           # ciclos/m
    if mode == "dip":
        # velocidad aparente |f / k| (m/ns, tiempo doble): eventos más lentos que v = pendientes fuertes
        with np.errstate(divide="ignore", invalid="ignore"):
            vapp = np.where(k != 0, np.abs(f / k), np.inf)
        lo, hi = v_m_ns * (1 - taper), v_m_ns * (1 + taper)
        m = np.clip((vapp - lo) / max(hi - lo, 1e-12), 0, 1)
        m = 0.5 - 0.5 * np.cos(np.pi * m)
    else:  # horizontal: quita |kx| pequeños (bandeo horizontal)
        ka = np.abs(k) * np.ones_like(f)
        lo, hi = k_cut * (1 - taper), k_cut * (1 + taper)
        m = np.clip((ka - lo) / max(hi - lo, 1e-12), 0, 1)
        m = 0.5 - 0.5 * np.cos(np.pi * m)
    return m


def fk_filter(data: np.ndarray, dt_ns: float, dx_m: float, mode: str, v_m_ns: float, k_cut: float,
              taper: float) -> np.ndarray:
    nt, nx = data.shape
    nt2, nx2 = _next_pow2(nt + nt // 2), _next_pow2(nx + nx // 2)
    pad = np.zeros((nt2, nx2))
    pad[:nt, :nx] = data
    F = np.fft.fft2(pad)
    F *= fk_mask(nt2, nx2, dt_ns, dx_m, mode, v_m_ns, k_cut, taper)
    return np.fft.ifft2(F).real[:nt, :nx].astype(np.float32)


def _run(rg: Radargram, p: dict[str, Any]) -> Radargram:
    if not rg.distance_calibrated:
        raise ValueError("El filtro F-K requiere distancia calibrada.")
    dx = float(np.median(np.diff(rg.x_m)))
    if dx <= 0 or np.max(np.abs(np.diff(rg.x_m) - dx)) > 0.01 * dx:
        raise ValueError("El filtro F-K requiere espaciamiento constante: agregue antes «Normalización de distancia».")
    out = fk_filter(rg.data, rg.dt_ns, dx, p["mode"], p["v_m_ns"], 1.0 / p["wavelength_m"], p["taper_pct"] / 100)
    return rg.replace(data=out)


register(
    StepDef(
        id="fk_filter",
        name="Filtro F-K",
        category="Filtros de frecuencia",
        what=(
            "Filtra en el dominio frecuencia–número de onda, donde cada pendiente del radargrama es una "
            "recta. «Pendientes fuertes» elimina eventos con velocidad aparente menor que v (ruido de "
            "aire inclinado, ramas de hipérbolas); «Bandeo horizontal» elimina eventos casi planos y "
            "muy continuos (alternativa suave a la remoción de fondo)."
        ),
        when=(
            "Con reflexiones del aire (postes, muros, vehículos) que cruzan el radargrama con pendientes "
            "fuertes, o con bandeo horizontal persistente. Precaución: quitar pendientes también atenúa "
            "las ramas de las hipérbolas útiles."
        ),
        params=(
            ParamSpec("mode", "Qué eliminar", "choice", "dip",
                      choices=(("dip", "Pendientes fuertes (velocidad aparente < v)"),
                               ("horizontal", "Bandeo horizontal (longitud de onda horizontal > L)")),
                      typical="Pendientes fuertes", tooltip="Tipo de evento que se atenúa."),
            ParamSpec("v_m_ns", "Velocidad aparente de corte", "float", 0.15, unit="m/ns", minimum=0.005,
                      maximum=5.0, step=0.01, decimals=3, typical="0,1 – 0,3 m/ns",
                      tooltip="Eventos con pendiente más fuerte (velocidad aparente menor, en tiempo doble de "
                      "viaje) se eliminan. Las ondas de aire tienen velocidad aparente ≈ 0,15 m/ns.",
                      visible_if=("mode", ("dip",))),
            ParamSpec("wavelength_m", "Longitud horizontal mínima", "float", 5.0, unit="m", minimum=0.05,
                      maximum=1000.0, step=0.5, decimals=2, typical="Mayor que los objetos de interés",
                      tooltip="Se eliminan los eventos que se repiten casi iguales en tramos más largos que L "
                      "(bandeo). Objetos más cortos que L se conservan.",
                      visible_if=("mode", ("horizontal",))),
            ParamSpec("taper_pct", "Transición", "float", 20.0, unit="%", minimum=1.0, maximum=90.0, step=5.0,
                      decimals=0, typical="10 – 30 %",
                      tooltip="Ancho de la transición suave del corte (evita oscilaciones de Gibbs)."),
        ),
        func=_run,
    )
)
