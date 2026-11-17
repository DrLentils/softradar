"""Hipérbolas de difracción: modelo, ajuste por puntos y velocidad / εr / profundidad.

Modelo (reflector puntual o cilindro de radio r, perfil perpendicular, antena monoestática):

    t(x) = (2 / v) · ( √((x − x0)² + (z + r)²) − r ),     z = profundidad al techo del objeto

Con r = 0 se reduce a t² = t0² + 4 (x − x0)² / v², con t0 = 2 z / v (ápice).
Sin Qt.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
from scipy.optimize import least_squares

from softradar.core.model import C_M_NS, epsr_from_velocity

V_MIN, V_MAX = 0.01, C_M_NS  # m/ns


class HyperbolaFitError(ValueError):
    pass


@dataclass(frozen=True)
class Hyperbola:
    x0_m: float        # posición del ápice
    t0_ns: float       # tiempo doble de viaje al techo del objeto (ápice)
    v_m_ns: float      # velocidad media hasta el objeto
    radius_m: float = 0.0
    rms_ns: float = 0.0   # error cuadrático medio del ajuste (0 si es manual)
    n_points: int = 0     # puntos usados (0 si es manual)
    label: str = ""

    @property
    def depth_m(self) -> float:
        """Profundidad al techo del objeto."""
        return self.v_m_ns * self.t0_ns / 2.0

    @property
    def epsr(self) -> float:
        return epsr_from_velocity(self.v_m_ns)

    def t_at(self, x: np.ndarray | float) -> np.ndarray:
        return hyperbola_time(np.asarray(x, dtype=np.float64), self.x0_m, self.t0_ns, self.v_m_ns, self.radius_m)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Hyperbola:
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


def hyperbola_time(x: np.ndarray, x0: float, t0: float, v: float, r: float = 0.0) -> np.ndarray:
    z = v * t0 / 2.0
    return (2.0 / v) * (np.sqrt((x - x0) ** 2 + (z + r) ** 2) - r)


def _linear_init(x: np.ndarray, t: np.ndarray) -> tuple[float, float, float]:
    """t² = a + b·x + c·x² (exacto para r = 0) → x0, t0, v."""
    A = np.column_stack([np.ones_like(x), x, x * x])
    (a, b, c), *_ = np.linalg.lstsq(A, t * t, rcond=None)
    if c <= 0:
        raise HyperbolaFitError(
            "Los puntos no forman una hipérbola abierta hacia abajo; marque puntos en ambas ramas "
            "o cerca del ápice."
        )
    x0 = -b / (2 * c)
    t0sq = a - c * x0 * x0
    v = 2.0 / np.sqrt(c)
    return float(x0), float(np.sqrt(max(t0sq, 1e-6))), float(v)


def fit_hyperbola(x_m, t_ns, radius_m: float = 0.0, label: str = "") -> Hyperbola:
    """Ajusta x0, t0 y v a puntos (x, t) marcados sobre una hipérbola (radio fijo)."""
    x = np.asarray(x_m, dtype=np.float64)
    t = np.asarray(t_ns, dtype=np.float64)
    if x.size < 3:
        raise HyperbolaFitError("Se requieren al menos 3 puntos para ajustar una hipérbola.")
    if np.ptp(x) <= 0:
        raise HyperbolaFitError("Los puntos deben estar en distintas posiciones horizontales.")
    if np.any(t <= 0):
        raise HyperbolaFitError("Hay puntos por encima del tiempo cero; corrija el tiempo cero primero.")
    x0, t0, v = _linear_init(x, t)
    lo_x, hi_x = x.min() - np.ptp(x), x.max() + np.ptp(x)
    x0 = float(np.clip(x0, lo_x + 1e-9, hi_x - 1e-9))
    v = float(np.clip(v, V_MIN * 1.01, V_MAX * 0.99))
    t0 = float(np.clip(t0, 1e-3, t.max()))

    def resid(p):
        return hyperbola_time(x, p[0], p[1], p[2], radius_m) - t

    res = least_squares(
        resid, x0=[x0, t0, v],
        bounds=([lo_x, 1e-6, V_MIN], [hi_x, t.max() * 1.5, V_MAX]),
    )
    x0, t0, v = (float(a) for a in res.x)
    rms = float(np.sqrt(np.mean(res.fun**2)))
    if v >= V_MAX * 0.999 or v <= V_MIN * 1.001:
        raise HyperbolaFitError(
            f"La velocidad ajustada ({v:.3f} m/ns) llega al límite físico; revise los puntos "
            "(¿pertenecen a la misma hipérbola?)."
        )
    return Hyperbola(x0, t0, v, radius_m, rms, int(x.size), label)


def mean_velocity(hyps: list[Hyperbola]) -> tuple[float, float]:
    """Velocidad media ponderada (1/rms²) y su desviación estándar."""
    if not hyps:
        raise ValueError("No hay hipérbolas medidas.")
    v = np.array([h.v_m_ns for h in hyps])
    w = np.array([1.0 / max(h.rms_ns, 0.05) ** 2 for h in hyps])
    vm = float(np.sum(w * v) / np.sum(w))
    sd = float(np.std(v, ddof=1)) if v.size > 1 else 0.0
    return vm, sd
