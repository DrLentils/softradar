"""Modelo de datos central: un radargrama (B-scan) con sus metadatos.

Convenciones:
- ``data`` es float32 con forma (n_muestras, n_trazas): filas = tiempo, columnas = trazas.
- Tiempos en nanosegundos (ns), distancias en metros (m), velocidades en m/ns.
- Las funciones de procesamiento nunca modifican un Radargram: devuelven uno nuevo (``replace``).
- Dominio vertical: ``"time"`` (filas = tiempo doble de viaje, ``t0_ns``/``dt_ns``) o ``"depth"``
  (filas = profundidad, ``z0_m``/``dz_m``, tras la conversión a profundidad). El código de
  presentación usa ``y_axis``/``dy``/``y_label``; ``t_ns`` solo existe en dominio de tiempo.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any

import numpy as np

C_M_NS = 0.299792458  # velocidad de la luz en el vacío (m/ns)


def velocity_from_epsr(epsr: float) -> float:
    """v = c / sqrt(εr), en m/ns."""
    return C_M_NS / np.sqrt(max(float(epsr), 1.0))


def epsr_from_velocity(v_m_ns: float) -> float:
    """εr = (c / v)²."""
    return (C_M_NS / float(v_m_ns)) ** 2


@dataclass(frozen=True)
class GpsTrack:
    """Coordenadas WGS84 por traza (interpoladas desde el archivo GPS)."""

    lon: np.ndarray
    lat: np.ndarray
    elev_m: np.ndarray


@dataclass(frozen=True)
class Radargram:
    data: np.ndarray                 # float32 (n_muestras, n_trazas)
    dt_ns: float                     # intervalo de muestreo (ns)
    x_m: np.ndarray                  # posición de cada traza (m, o número de traza si no hay calibración)
    t0_ns: float = 0.0               # tiempo de la primera muestra relativo al tiempo cero (ns)
    v_m_ns: float = 0.1              # velocidad para conversión a profundidad (m/ns)
    antenna_mhz: float | None = None
    distance_calibrated: bool = False  # True si x_m está en metros reales
    marks: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int64))  # índices de traza
    gps: GpsTrack | None = None
    header: dict[str, Any] = field(default_factory=dict)  # encabezado original (solo lectura)
    source_path: str = ""
    channel: int = 0
    domain: str = "time"             # "time" | "depth"
    z0_m: float = 0.0                # profundidad de la primera fila (dominio de profundidad)
    dz_m: float = 0.0                # paso en profundidad (dominio de profundidad)
    datum_m: float = float("nan")    # cota de referencia tras la corrección topográfica (m)

    def __post_init__(self) -> None:
        if self.data.ndim != 2:
            raise ValueError("data debe ser 2D (muestras × trazas)")
        if self.data.dtype != np.float32:
            object.__setattr__(self, "data", self.data.astype(np.float32))
        if len(self.x_m) != self.data.shape[1]:
            raise ValueError("x_m debe tener una posición por traza")

    # --- propiedades derivadas ---
    @property
    def n_samples(self) -> int:
        return self.data.shape[0]

    @property
    def n_traces(self) -> int:
        return self.data.shape[1]

    @property
    def is_depth(self) -> bool:
        return self.domain == "depth"

    @property
    def t_ns(self) -> np.ndarray:
        """Eje de tiempo de cada muestra (ns), relativo al tiempo cero."""
        if self.is_depth:
            raise ValueError("El radargrama ya está convertido a profundidad (no tiene eje de tiempo).")
        return self.t0_ns + np.arange(self.n_samples, dtype=np.float64) * self.dt_ns

    @property
    def z_m(self) -> np.ndarray:
        """Profundidad de cada fila: directa en dominio de profundidad; v·t/2 en tiempo."""
        if self.is_depth:
            return self.z0_m + np.arange(self.n_samples, dtype=np.float64) * self.dz_m
        return self.depth_from_time(self.t_ns)

    # --- eje vertical genérico (presentación) ---
    @property
    def y_axis(self) -> np.ndarray:
        return self.z_m if self.is_depth else self.t_ns

    @property
    def dy(self) -> float:
        return self.dz_m if self.is_depth else self.dt_ns

    @property
    def y0(self) -> float:
        return self.z0_m if self.is_depth else self.t0_ns

    @property
    def has_datum(self) -> bool:
        return bool(np.isfinite(self.datum_m))

    @property
    def y_label(self) -> str:
        if self.is_depth:
            return f"Profundidad bajo la cota {self.datum_m:.2f} m (m)".replace(".", ",") if self.has_datum \
                else "Profundidad (m)"
        return "Tiempo doble de viaje (ns)" + (" desde la cota de referencia" if self.has_datum else "")

    @property
    def y_unit(self) -> str:
        return "m" if self.is_depth else "ns"

    @property
    def fs_mhz(self) -> float:
        """Frecuencia de muestreo (MHz)."""
        return 1000.0 / self.dt_ns

    @property
    def epsr(self) -> float:
        return epsr_from_velocity(self.v_m_ns)

    def depth_from_time(self, t_ns: np.ndarray | float) -> np.ndarray | float:
        """Profundidad (m) = v · t / 2 (tiempo doble de viaje)."""
        return self.v_m_ns * np.asarray(t_ns) / 2.0

    def replace(self, **changes: Any) -> Radargram:
        return dataclasses.replace(self, **changes)
