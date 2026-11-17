"""Migración a velocidad constante: Kirchhoff (suma de difracciones) y Stolt (F-K).

Ambas colapsan las hipérbolas de difracción en su ápice y llevan los reflectores inclinados a su
posición real. Requieren tiempo cero corregido, distancia calibrada y espaciamiento constante
(use «Normalización de distancia»). Las muestras anteriores al tiempo cero no se modifican.
"""

from __future__ import annotations

from typing import Any

import numba
import numpy as np

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register

CAT = "Migración"


def _uniform_dx(rg: Radargram) -> float:
    if not rg.distance_calibrated:
        raise ValueError("La migración requiere distancia calibrada (eje en metros).")
    if rg.n_traces < 4:
        raise ValueError("La migración requiere al menos 4 trazas.")
    d = np.diff(np.asarray(rg.x_m, dtype=np.float64))
    dx = float(np.median(d))
    if dx <= 0 or np.max(np.abs(d - dx)) > 0.01 * dx:
        raise ValueError(
            "La migración requiere espaciamiento constante entre trazas: agregue antes "
            "«Normalización de distancia»."
        )
    return dx


def _split_at_zero(rg: Radargram) -> int:
    """Índice de la primera muestra con t ≥ 0."""
    i0 = int(np.ceil(-rg.t0_ns / rg.dt_ns - 1e-9)) if rg.t0_ns < 0 else 0
    if i0 >= rg.n_samples - 4:
        raise ValueError("No hay muestras después del tiempo cero; corrija el tiempo cero.")
    return i0


# ------------------------------------------------------------------------------------- Kirchhoff

@numba.njit(parallel=True, cache=True, fastmath=True)
def _kirchhoff_kernel(data, t0, dt, dx, v, half_ap):  # pragma: no cover - compilado
    ns, ntr = data.shape
    out = np.zeros_like(data)
    k2 = (2.0 / v) ** 2
    for i in numba.prange(ntr):
        k_lo = max(0, i - half_ap)
        k_hi = min(ntr - 1, i + half_ap)
        for j in range(ns):
            tj = t0 + j * dt
            if tj <= 0.0:
                continue
            acc = 0.0
            wsum = 0.0
            for k in range(k_lo, k_hi + 1):
                h = (k - i) * dx
                tk = np.sqrt(tj * tj + k2 * h * h)
                s = (tk - t0) / dt
                if s >= ns - 1:
                    continue
                s0 = int(s)
                f = s - s0
                taper = 1.0
                edge = half_ap - abs(k - i)
                if half_ap > 4 and edge < half_ap // 5:
                    taper = 0.5 - 0.5 * np.cos(np.pi * edge / (half_ap // 5 + 1e-9))
                c = tj / tk  # coseno del ángulo de incidencia
                w = c * c * taper  # cos²: limita el rastro vertical de las ramas lejanas
                acc += w * ((1.0 - f) * data[s0, k] + f * data[s0 + 1, k])
                wsum += w
            if wsum > 0.0:
                out[j, i] = acc / wsum
    return out


def kirchhoff_migrate(data: np.ndarray, t0_ns: float, dt_ns: float, dx_m: float, v_m_ns: float,
                      aperture_m: float) -> np.ndarray:
    half_ap = int(max(1, round(aperture_m / dx_m)))
    return _kirchhoff_kernel(np.ascontiguousarray(data, dtype=np.float64), float(t0_ns), float(dt_ns),
                             float(dx_m), float(v_m_ns), half_ap)


def _run_kirchhoff(rg: Radargram, p: dict[str, Any]) -> Radargram:
    dx = _uniform_dx(rg)
    i0 = _split_at_zero(rg)
    mig = kirchhoff_migrate(rg.data[i0:], rg.t0_ns + i0 * rg.dt_ns, rg.dt_ns, dx, p["v_m_ns"], p["aperture_m"])
    out = rg.data.copy()
    out[i0:] = mig
    return rg.replace(data=out.astype(np.float32), v_m_ns=p["v_m_ns"])


def _suggest_mig(rg: Radargram) -> dict[str, Any]:
    v = float(rg.v_m_ns)
    try:
        zmax = v * float(rg.t_ns[-1]) / 2.0
    except ValueError:
        zmax = 2.0
    return {"v_m_ns": round(v, 4), "aperture_m": round(max(0.5, min(zmax, 10.0)), 1)}


_V_SPEC = ParamSpec(
    "v_m_ns", "Velocidad", "float", 0.1, unit="m/ns", minimum=0.01, maximum=0.2998, step=0.002, decimals=4,
    typical="Medida con hipérbolas; suelo 0,06 – 0,12 m/ns",
    tooltip="Velocidad media del medio. Con la correcta las hipérbolas colapsan en un punto; "
    "si es baja quedan «sonrisas» (subcorrección) y si es alta, cruces en X (sobrecorrección). "
    "Valor sugerido: la velocidad del radargrama (Archivo → Encabezado o herramienta de hipérbolas).",
)

register(
    StepDef(
        id="migration_kirchhoff",
        name="Migración de Kirchhoff",
        category=CAT,
        what=(
            "Suma la energía a lo largo de cada hipérbola de difracción teórica y la deposita en su "
            "ápice (suma de difracciones ponderada por cos² del ángulo y ventana de apertura). Colapsa "
            "hipérbolas y reubica reflectores inclinados."
        ),
        when=(
            "Para localizar con precisión objetos (tuberías, varillas, bloques) y presentar la "
            "geometría real. Requiere la velocidad medida con hipérbolas. Robusta con topografía "
            "suave y apertura limitada; más lenta que Stolt en perfiles largos."
        ),
        params=(
            _V_SPEC,
            ParamSpec(
                "aperture_m", "Apertura (semiancho)", "float", 2.0, unit="m", minimum=0.05, maximum=200.0,
                step=0.1, decimals=2, typical="≈ profundidad máxima de interés",
                tooltip="Distancia horizontal a cada lado que se suma. Mayor apertura enfoca mejor "
                "las ramas lejanas pero tarda más y suma más ruido. Regla práctica: igual a la "
                "profundidad máxima de interés (ángulos de hasta 45°).",
            ),
        ),
        func=_run_kirchhoff,
        suggest=_suggest_mig,
        notes="Las amplitudes migradas son promedios ponderados: compare formas, no valores absolutos.",
    )
)


# ------------------------------------------------------------------------------------------ Stolt

def _next_pow2(n: int) -> int:
    return 1 << int(np.ceil(np.log2(max(2, n))))


def stolt_migrate(data: np.ndarray, dt_ns: float, dx_m: float, v_m_ns: float) -> np.ndarray:
    """Migración F-K de Stolt (reflector explosivo, velocidad v/2). ``data`` empieza en t = 0."""
    nt, nx = data.shape
    nt2, nx2 = _next_pow2(2 * nt), _next_pow2(2 * nx)
    pad = np.zeros((nt2, nx2))
    pad[:nt, :nx] = data
    D = np.fft.fftshift(np.fft.fft2(pad), axes=0)
    w = np.fft.fftshift(2 * np.pi * np.fft.fftfreq(nt2, dt_ns))          # rad/ns (ordenado)
    kx = 2 * np.pi * np.fft.fftfreq(nx2, dx_m)                           # rad/m
    ve = v_m_ns / 2.0
    M = np.zeros_like(D)
    for c in range(nx2):
        a = ve * kx[c]
        w_in = np.sign(w) * np.sqrt(w * w + a * a)
        col = D[:, c]
        re = np.interp(w_in, w, col.real, left=0.0, right=0.0)
        im = np.interp(w_in, w, col.imag, left=0.0, right=0.0)
        with np.errstate(invalid="ignore", divide="ignore"):
            jac = np.where(w_in != 0, np.abs(w) / np.abs(w_in), 0.0)
        M[:, c] = (re + 1j * im) * jac
    m = np.fft.ifft2(np.fft.ifftshift(M, axes=0)).real
    return m[:nt, :nx]


def _run_stolt(rg: Radargram, p: dict[str, Any]) -> Radargram:
    dx = _uniform_dx(rg)
    i0 = _split_at_zero(rg)
    out = rg.data.astype(np.float64).copy()
    out[i0:] = stolt_migrate(out[i0:], rg.dt_ns, dx, p["v_m_ns"])
    return rg.replace(data=out.astype(np.float32), v_m_ns=p["v_m_ns"])


register(
    StepDef(
        id="migration_stolt",
        name="Migración de Stolt (F-K)",
        category=CAT,
        what=(
            "Migración en el dominio frecuencia-número de onda: remapea el espectro 2D para "
            "velocidad constante. Exacta para velocidad uniforme y muy rápida."
        ),
        when=(
            "Perfiles largos o muchos archivos (lote) con velocidad aproximadamente uniforme. Con "
            "fuertes cambios laterales o verticales de velocidad prefiera Kirchhoff con la "
            "velocidad del intervalo de interés."
        ),
        params=(_V_SPEC,),
        func=_run_stolt,
        suggest=lambda rg: {"v_m_ns": round(float(rg.v_m_ns), 4)},
        notes="Se rellena con ceros al doble de tamaño para evitar el efecto de borde circular de la FFT.",
    )
)
