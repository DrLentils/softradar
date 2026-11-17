"""Archivo DZT de demostración con eventos conocidos (para probar la app sin datos reales)."""

from __future__ import annotations

import datetime as _dt
import os

from softradar.core.synthetic import SyntheticSpec, make_synthetic
from softradar.io.dzt_writer import write_dzt

DEMO_DESCRIPTION = (
    "Demostración SoftRadar: antena 400 MHz, v = 0,10 m/ns (er = 9), 50 trazas/m. "
    "Tuberías a 0,5 m (x = 3 m), 1,0 m (x = 8 m) y 1,6 m (x = 14 m); capas a 25 y 45 ns; "
    "con «wow», atenuación de 0,4 dB/ns y ruido."
)


def write_demo_dzt(path: str | os.PathLike, n_traces: int = 1000) -> None:
    spec = SyntheticSpec(
        n_traces=n_traces, n_samples=1024, dt_ns=0.0625, f_mhz=400.0, v_m_ns=0.1, dx_m=0.02,
        t_direct_ns=6.0, direct_amp=6.0,
        hyperbolas=[(3.0, 0.5, 2.0), (8.0, 1.0, 2.0), (14.0, 1.6, 2.5)],
        layers=[(25.0, 0.8), (45.0, 0.6)],
        atten_db_ns=0.4, wow_amp=10.0, dc=1.5, noise=0.003, seed=7,
    )
    rg = make_synthetic(spec)
    marks = [int(m / spec.dx_m) for m in (5.0, 10.0, 15.0) if m / spec.dx_m < n_traces]
    write_dzt(
        path, rg.data, range_ns=spec.n_samples * spec.dt_ns, spm=1.0 / spec.dx_m, sps=64.0,
        mpm=5.0, epsr=8.98755, antenna="50400S", marks=marks,
        date=_dt.datetime(2026, 11, 17, 10, 30, 0), text=DEMO_DESCRIPTION,
    )
