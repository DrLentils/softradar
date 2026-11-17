"""Deconvolución por operador de Wiener: de espiga (gap = 1 muestra) o predictiva (gap > 1)."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy.linalg import solve_toeplitz
from scipy.signal import fftconvolve
from scipy.signal.windows import tukey

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register


def autocorr(x: np.ndarray, nlags: int) -> np.ndarray:
    """Autocorrelación (por columnas) hasta ``nlags`` retardos, vía FFT."""
    n = x.shape[0]
    nfft = 1 << int(np.ceil(np.log2(2 * n)))
    X = np.fft.rfft(x, nfft, axis=0)
    r = np.fft.irfft(X * np.conj(X), nfft, axis=0)[:nlags]
    return r


def wiener_operator(r: np.ndarray, n_op: int, gap: int, prewhite: float) -> np.ndarray:
    """Operador de error de predicción [1, 0…0, −a] (longitud gap + n_op) para autocorrelación r."""
    r = r.astype(np.float64).copy()
    if r[0] <= 0:
        return np.r_[1.0, np.zeros(gap + n_op - 1)]
    r[0] *= 1.0 + prewhite
    a = solve_toeplitz(r[:n_op], r[gap:gap + n_op])
    op = np.zeros(gap + n_op)
    op[0] = 1.0
    op[gap:] = -a
    return op


def deconvolve(data: np.ndarray, dt_ns: float, t0_ns: float, op_ns: float, gap_ns: float, prewhite_pct: float,
               win: tuple[float, float], single: bool) -> np.ndarray:
    ns, ntr = data.shape
    n_op = max(2, int(round(op_ns / dt_ns)))
    gap = max(1, int(round(gap_ns / dt_ns)))
    i0 = int(np.clip(round((win[0] - t0_ns) / dt_ns), 0, ns - 2))
    i1 = int(np.clip(round((win[1] - t0_ns) / dt_ns), i0 + 2, ns))
    if i1 - i0 < gap + n_op + 2:
        raise ValueError("La ventana de diseño es más corta que el operador: amplíela o acorte el operador.")
    # Tukey 10 %: solo suaviza los bordes. Una ventana de Hann completa deforma la autocorrelación
    # (en una reverberación de razón −0,6 la medía como −0,8) y el operador queda mal diseñado.
    seg = data[i0:i1].astype(np.float64) * tukey(i1 - i0, 0.1)[:, None]
    r = autocorr(seg, gap + n_op)
    out = np.empty_like(data, dtype=np.float64)
    if single:
        op = wiener_operator(r.mean(axis=1), n_op, gap, prewhite_pct / 100)
        out[:] = fftconvolve(data.astype(np.float64), op[:, None], axes=0)[:ns]
    else:
        for k in range(ntr):
            op = wiener_operator(r[:, k], n_op, gap, prewhite_pct / 100)
            out[:, k] = fftconvolve(data[:, k].astype(np.float64), op)[:ns]
    return out.astype(np.float32)


def _run(rg: Radargram, p: dict[str, Any]) -> Radargram:
    gap = rg.dt_ns if p["kind"] == "spike" else p["gap_ns"]
    end = p["win_end_ns"] if p["win_end_ns"] > p["win_start_ns"] else float(rg.t_ns[-1])
    out = deconvolve(rg.data, rg.dt_ns, rg.t0_ns, p["op_ns"], gap, p["prewhite_pct"],
                     (p["win_start_ns"], end), p["operator"] == "single")
    return rg.replace(data=out)


def _suggest(rg: Radargram) -> dict[str, Any]:
    T = 1000.0 / rg.antenna_mhz if rg.antenna_mhz else 20 * rg.dt_ns
    return {"op_ns": round(2 * T, 2), "gap_ns": round(T / 2, 2)}


register(
    StepDef(
        id="deconvolution",
        name="Deconvolución",
        category="Filtros de frecuencia",
        what=(
            "Diseña un filtro de Wiener a partir de la autocorrelación de los datos. «De espiga» "
            "comprime la ondícula para mejorar la resolución vertical; «Predictiva» elimina las "
            "repeticiones (reverberaciones, múltiples) a partir del retardo indicado."
        ),
        when=(
            "Con reverberaciones de la antena o múltiples de capas someras (predictiva), o para separar "
            "reflectores cercanos (de espiga). En GPR la ondícula cambia con la profundidad: use un "
            "operador único (promedio de trazas) y verifique el resultado. La de espiga supone una "
            "ondícula de fase mínima: con la ondícula de GPR (fase cercana a cero) rota la fase de los "
            "reflectores y realza el ruido de alta frecuencia (aplique después un pasabanda)."
        ),
        params=(
            ParamSpec("kind", "Tipo", "choice", "predictive",
                      choices=(("predictive", "Predictiva (quita repeticiones)"),
                               ("spike", "De espiga (comprime la ondícula)")),
                      typical="Predictiva", tooltip="De espiga = predictiva con retardo de una muestra."),
            ParamSpec("op_ns", "Longitud del operador", "float", 5.0, unit="ns", minimum=0.1, maximum=500.0,
                      step=0.5, decimals=2, typical="1 – 3 períodos de la antena",
                      tooltip="Duración del filtro. Debe abarcar la reverberación que se quiere eliminar."),
            ParamSpec("gap_ns", "Retardo de predicción", "float", 1.25, unit="ns", minimum=0.01, maximum=500.0,
                      step=0.25, decimals=2, typical="≈ medio período (conserva la ondícula)",
                      tooltip="Lo que ocurre antes de este retardo se conserva; lo predecible después se quita. "
                      "Un retardo igual al primer cruce por cero de la autocorrelación conserva la ondícula.",
                      visible_if=("kind", ("predictive",))),
            ParamSpec("prewhite_pct", "Preblanqueo", "float", 1.0, unit="%", minimum=0.0, maximum=50.0, step=0.5,
                      decimals=1, typical="0,1 – 5 %",
                      tooltip="Ruido blanco agregado a la autocorrelación: estabiliza el operador. Más alto = "
                      "efecto más suave."),
            ParamSpec("operator", "Operador", "choice", "single",
                      choices=(("single", "Único (promedio de todas las trazas)"), ("per_trace", "Uno por traza")),
                      typical="Único", tooltip="Un operador común es más estable con datos ruidosos."),
            ParamSpec("win_start_ns", "Ventana de diseño: desde", "float", 0.0, unit="ns", minimum=-1000.0,
                      maximum=10000.0, step=1.0, decimals=1, typical="Después de la onda directa",
                      tooltip="Intervalo usado para medir la autocorrelación."),
            ParamSpec("win_end_ns", "Ventana de diseño: hasta", "float", 0.0, unit="ns", minimum=0.0,
                      maximum=10000.0, step=1.0, decimals=1, typical="0 = hasta el final",
                      tooltip="Fin del intervalo de diseño. 0 = hasta la última muestra."),
        ),
        func=_run,
        suggest=_suggest,
    )
)
