"""Radargramas sintéticos con parámetros conocidos (pruebas y demostración)."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from softradar.core.model import Radargram


def ricker(tau_ns: np.ndarray, f_mhz: float) -> np.ndarray:
    """Ondícula de Ricker centrada en τ = 0 (τ en ns, f en MHz)."""
    a = (np.pi * f_mhz * 1e-3 * tau_ns) ** 2
    return (1.0 - 2.0 * a) * np.exp(-a)


@dataclass
class SyntheticSpec:
    n_traces: int = 400
    n_samples: int = 512
    dt_ns: float = 0.1
    f_mhz: float = 400.0
    v_m_ns: float = 0.1
    dx_m: float = 0.02
    t_direct_ns: float = 8.0          # posición de la onda directa (= tiempo cero real)
    direct_amp: float = 5.0
    hyperbolas: list[tuple[float, float, float]] = field(
        default_factory=lambda: [(4.0, 0.6, 1.0)]  # (x0 m, profundidad m, amplitud)
    )
    layers: list[tuple[float, float]] = field(default_factory=list)  # (t ns desde t0, amplitud)
    atten_db_ns: float = 0.0          # atenuación aplicada a los eventos (dB/ns)
    wow_amp: float = 0.0              # amplitud de la deriva de baja frecuencia
    dc: float = 0.0
    noise: float = 0.0
    seed: int = 0


def make_synthetic(spec: SyntheticSpec | None = None) -> Radargram:
    s = spec or SyntheticSpec()
    rng = np.random.default_rng(s.seed)
    t = np.arange(s.n_samples) * s.dt_ns
    x = np.arange(s.n_traces) * s.dx_m
    data = np.zeros((s.n_samples, s.n_traces), dtype=np.float64)

    def add_event(t_ev: np.ndarray, amp: float) -> None:
        att = 10 ** (-s.atten_db_ns * (t_ev - s.t_direct_ns).clip(0) / 20.0)
        data[:] += amp * att[None, :] * ricker(t[:, None] - t_ev[None, :], s.f_mhz)

    add_event(np.full(s.n_traces, s.t_direct_ns), s.direct_amp)
    for t_l, amp in s.layers:
        add_event(np.full(s.n_traces, s.t_direct_ns + t_l), amp)
    for x0, depth, amp in s.hyperbolas:
        t_ev = s.t_direct_ns + 2.0 * np.sqrt(depth**2 + (x - x0) ** 2) / s.v_m_ns
        add_event(t_ev, amp)
    if s.wow_amp:
        data += s.wow_amp * np.exp(-t / (0.25 * t[-1]))[:, None]
    data += s.dc
    if s.noise:
        data += rng.normal(0, s.noise, data.shape)
    return Radargram(
        data=data.astype(np.float32),
        dt_ns=s.dt_ns,
        x_m=x,
        v_m_ns=s.v_m_ns,
        antenna_mhz=s.f_mhz,
        distance_calibrated=True,
        source_path="sintetico.dzt",
    )
