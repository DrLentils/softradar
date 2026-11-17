"""Corrección de tiempo cero."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.ndimage import uniform_filter1d

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register


def _highpass(data: np.ndarray, dt_ns: float, antenna_mhz: float | None) -> np.ndarray:
    """Quita DC y «wow» antes de detectar el arribo (media móvil de un período).

    Los bordes se rellenan por reflexión impar (2·x0 − x), que conserva la pendiente: un
    relleno «nearest» deja un residuo en las primeras muestras cuando el wow es fuerte y
    el detector se dispararía en la muestra 0.
    """
    period_ns = 1000.0 / antenna_mhz if antenna_mhz else 20 * dt_ns
    n = max(3, int(round(period_ns / dt_ns)))
    ns = data.shape[0]
    if ns < 4:
        return data - data.mean(axis=0, keepdims=True)
    p = min(n, ns - 1)
    d = data.astype(np.float64, copy=False)
    head = 2.0 * d[:1] - d[1 : p + 1][::-1]
    tail = 2.0 * d[-1:] - d[-p - 1 : -1][::-1]
    ext = np.concatenate([head, d, tail])
    hp = ext - uniform_filter1d(ext, size=n, axis=0, mode="nearest")
    return hp[p : p + ns]


def _envelope_mean(data: np.ndarray, dt_ns: float, antenna_mhz: float | None) -> np.ndarray:
    """Traza media de |amplitud| tras quitar DC y «wow» de cada traza."""
    return np.mean(np.abs(_highpass(data, dt_ns, antenna_mhz)), axis=1)


def first_break_index(trace_abs: np.ndarray, threshold_pct: float) -> int:
    """Primera muestra cuya amplitud supera el umbral (% del máximo)."""
    peak = float(np.max(trace_abs))
    if peak <= 0:
        return 0
    above = np.flatnonzero(trace_abs >= peak * threshold_pct / 100.0)
    return int(above[0]) if above.size else 0


PEAK_FRACTION = 0.4  # un lóbulo cuenta como «pico» si alcanza este % del máximo de la onda directa


def first_peak_index(env: np.ndarray, start: int, n_period: int) -> int:
    """Primer máximo local de la envolvente, desde ``start``, que alcance PEAK_FRACTION del máximo.

    Se busca en dos períodos de la antena (la onda directa completa). Antes se tomaba el máximo
    dentro de un período desde el primer arribo, y el resultado saltaba entre los dos primeros
    lóbulos según cayera el borde de la ventana (datos reales SIR 3000: ≈6,5 frente a ≈7,5 ns).
    Con el umbral relativo se descarta el precursor débil (≈10–25 %) y se elige siempre el primer
    lóbulo fuerte.
    """
    seg = env[start : start + 2 * n_period + 1]
    if seg.size < 3:
        return start
    level = PEAK_FRACTION * float(seg.max())
    inner = seg[1:-1]
    is_peak = (inner >= seg[:-2]) & (inner > seg[2:]) & (inner >= level)
    idx = np.flatnonzero(is_peak)
    return start + (int(idx[0]) + 1 if idx.size else int(np.argmax(seg)))


def detect_time_zero(
    data: np.ndarray, dt_ns: float, mode: str, threshold_pct: float, antenna_mhz: float | None
) -> float:
    """Tiempo cero (ns, desde la primera muestra) detectado en la traza media."""
    env = _envelope_mean(data, dt_ns, antenna_mhz)
    ib = first_break_index(env, threshold_pct)
    if mode == "auto_peak":
        period_ns = 1000.0 / antenna_mhz if antenna_mhz else 20 * dt_ns
        n = max(2, int(round(period_ns / dt_ns)))
        ib = first_peak_index(env, ib, n)
    return ib * dt_ns


def align_traces(
    data: np.ndarray, threshold_pct: float, dt_ns: float = 1.0, antenna_mhz: float | None = None
) -> np.ndarray:
    """Desplaza cada traza (muestras enteras) para alinear su primer arribo con la mediana."""
    a = np.abs(_highpass(data, dt_ns, antenna_mhz))
    peak = a.max(axis=0)
    peak[peak == 0] = 1.0
    above = a >= peak[None, :] * threshold_pct / 100.0
    idx = np.argmax(above, axis=0)
    ref = int(np.median(idx))
    shift = idx - ref
    ns = data.shape[0]
    rows = np.arange(ns)[:, None] + shift[None, :]
    rows = np.clip(rows, 0, ns - 1)
    return np.take_along_axis(data, rows, axis=0)


def apply_time_zero(rg: Radargram, t_zero_axis_ns: float) -> Radargram:
    """Recorta las muestras anteriores al tiempo cero (expresado en el eje actual)."""
    i0 = int(np.floor((t_zero_axis_ns - rg.t0_ns) / rg.dt_ns + 1e-9))
    i0 = int(np.clip(i0, 0, rg.n_samples - 2))
    new_t0 = (rg.t0_ns + i0 * rg.dt_ns) - t_zero_axis_ns
    return rg.replace(data=np.ascontiguousarray(rg.data[i0:]), t0_ns=float(new_t0))


def _run(rg: Radargram, p: dict[str, Any]) -> Radargram:
    data = rg.data
    if p["align"]:
        data = align_traces(data, p["threshold_pct"], rg.dt_ns, rg.antenna_mhz)
        rg = rg.replace(data=data)
    if p["mode"] == "manual":
        tz = p["t0_ns"]
    else:
        tz = rg.t0_ns + detect_time_zero(
            data, rg.dt_ns, p["mode"], p["threshold_pct"], rg.antenna_mhz
        )
    return apply_time_zero(rg, tz)


register(
    StepDef(
        id="time_zero",
        name="Corrección de tiempo cero",
        category="Correcciones básicas",
        what=(
            "Define el instante en que la onda sale de la antena (tiempo cero) y elimina las "
            "muestras anteriores, para que los tiempos y profundidades se midan desde la superficie."
        ),
        when=(
            "Siempre, como primer paso. Usar el modo automático por primer arribo en la mayoría de "
            "los casos; el manual cuando la onda directa es débil o hay ruido antes del arribo."
        ),
        params=(
            ParamSpec(
                "mode", "Modo", "choice", "auto_break",
                choices=(
                    ("auto_break", "Automático: primer arribo (umbral)"),
                    ("auto_peak", "Automático: primer pico de la onda directa"),
                    ("manual", "Manual"),
                ),
                typical="Primer arribo",
                tooltip="Cómo se determina el tiempo cero. «Primer pico»: primer lóbulo de la onda "
                "directa que alcanza el 40 % de su amplitud máxima (ignora el precursor débil).",
            ),
            ParamSpec(
                "threshold_pct", "Umbral de detección", "float", 10.0, unit="%",
                minimum=1.0, maximum=90.0, step=1.0, decimals=1, typical="5 – 20 %",
                tooltip="Porcentaje de la amplitud máxima de la traza media que define el primer "
                "arribo. Más bajo = detecta antes (más sensible al ruido).",
                visible_if=("mode", ("auto_break", "auto_peak")),
            ),
            ParamSpec(
                "t0_ns", "Tiempo cero", "float", 0.0, unit="ns",
                minimum=-1000.0, maximum=10000.0, step=0.1, decimals=2,
                typical="Posición del primer arribo",
                tooltip="Tiempo (ns, en el eje actual) que pasará a ser t = 0. "
                "Léalo con el cursor sobre el radargrama.",
                visible_if=("mode", ("manual",)),
            ),
            ParamSpec(
                "align", "Alinear trazas", "bool", False, typical="No",
                tooltip="Desplaza cada traza para alinear su primer arribo (corrige saltos de "
                "tiempo cero por deriva térmica o acople variable de la antena).",
            ),
        ),
        func=_run,
    )
)
