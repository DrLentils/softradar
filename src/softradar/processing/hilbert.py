"""Atributos instantáneos por transformada de Hilbert."""

from __future__ import annotations

import numpy as np
from scipy.signal import hilbert

from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register


def attributes(data: np.ndarray, dt_ns: float, attr: str) -> np.ndarray:
    a = hilbert(data.astype(np.float64), axis=0)
    if attr == "envelope":
        return np.abs(a).astype(np.float32)
    phase = np.angle(a)
    if attr == "phase":
        return np.degrees(phase).astype(np.float32)
    if attr == "cos_phase":
        return np.cos(phase).astype(np.float32)
    # frecuencia instantánea (MHz): derivada de la fase desenvuelta
    up = np.unwrap(phase, axis=0)
    f = np.gradient(up, dt_ns, axis=0) / (2 * np.pi) * 1000.0
    return np.clip(f, 0, None).astype(np.float32)


register(
    StepDef(
        id="hilbert",
        name="Atributos de Hilbert",
        category="Filtros de frecuencia",
        what=(
            "Calcula la traza analítica y reemplaza los datos por un atributo instantáneo: envolvente "
            "(energía reflejada sin oscilación), fase, coseno de la fase (continuidad de reflectores "
            "independiente de la amplitud) o frecuencia instantánea (MHz)."
        ),
        when=(
            "Envolvente: localizar objetos y zonas de alta reflectividad, mapas de amplitud. Coseno de la "
            "fase: seguir reflectores débiles o capas finas. Frecuencia: zonas de atenuación (humedad, "
            "arcilla). Va al final del flujo, después de ganancias y filtros."
        ),
        params=(
            ParamSpec("attribute", "Atributo", "choice", "envelope",
                      choices=(("envelope", "Envolvente (amplitud instantánea)"),
                               ("phase", "Fase instantánea (grados)"),
                               ("cos_phase", "Coseno de la fase"),
                               ("frequency", "Frecuencia instantánea (MHz)")),
                      typical="Envolvente", tooltip="Atributo que reemplaza la amplitud."),
        ),
        func=lambda rg, p: rg.replace(data=attributes(rg.data, rg.dt_ns, p["attribute"])),
    )
)
