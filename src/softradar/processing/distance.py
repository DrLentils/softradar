"""Distancia: normalización por marcas, remuestreo a paso constante, recorte e inversión."""

from __future__ import annotations

from typing import Any

import numpy as np

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register
from softradar.processing.traces import resample_to_positions, take_traces


def clean_marks(marks: np.ndarray, min_fraction: float = 0.25) -> np.ndarray:
    """Marcas ordenadas sin pulsaciones dobles.

    Una marca a menos de ``min_fraction`` de la separación típica (mediana) de la anterior se
    considera repetida (p. ej. un SIR 3000 real con marcas en las trazas 0, 1 y 100) y se ignora.
    """
    m = np.unique(np.asarray(marks, dtype=np.int64))
    if m.size < 3:
        return m[np.append(True, np.diff(m) >= 2)] if m.size == 2 else m
    gap = float(np.median(np.diff(m)))
    keep = [int(m[0])]
    for v in m[1:]:
        if v - keep[-1] >= max(2.0, min_fraction * gap):
            keep.append(int(v))
    return np.asarray(keep, dtype=np.int64)


def positions_from_marks(n_traces: int, marks: np.ndarray, spacing_m: float, first_m: float) -> np.ndarray:
    """Posición de cada traza interpolando linealmente entre marcas equiespaciadas.

    Antes de la primera y después de la última marca se extrapola con la velocidad de avance
    (m/traza) del tramo vecino.
    """
    m = clean_marks(marks)
    if m.size < 2:
        raise ValueError(
            "La normalización por marcas requiere al menos 2 marcas de usuario distintas "
            f"(el perfil tiene {m.size})."
        )
    xm = first_m + spacing_m * np.arange(m.size)
    i = np.arange(n_traces, dtype=np.float64)
    x = np.interp(i, m, xm)
    left, right = i < m[0], i > m[-1]
    x[left] = xm[0] + (i[left] - m[0]) * spacing_m / (m[1] - m[0])
    x[right] = xm[-1] + (i[right] - m[-1]) * spacing_m / (m[-1] - m[-2])
    return x


def uniform_axis(x0: float, x1: float, dx: float) -> np.ndarray:
    n = int(np.floor((x1 - x0) / dx + 1e-6)) + 1
    return x0 + dx * np.arange(n)


def positions_from_gps(rg: Radargram, smooth_traces: int) -> np.ndarray:
    """Distancia acumulada a lo largo del recorrido GPS (en UTM), suavizado para no sumar el ruido."""
    from scipy.ndimage import uniform_filter1d

    from softradar.export.crs import to_crs

    if rg.gps is None:
        raise ValueError("El perfil no tiene GPS: cargue el archivo de posiciones o use otro modo.")
    e, n, _, _ = to_crs(rg.gps.lon, rg.gps.lat, "utm")
    if smooth_traces > 1:
        e = uniform_filter1d(e, smooth_traces, mode="nearest")
        n = uniform_filter1d(n, smooth_traces, mode="nearest")
    return np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(e), np.diff(n)))])


def _run_distance(rg: Radargram, p: dict[str, Any]) -> Radargram:
    dx = p["dx_m"]
    if p["mode"] == "marks":
        x = positions_from_marks(rg.n_traces, rg.marks, p["mark_spacing_m"], p["first_mark_m"])
    elif p["mode"] == "gps":
        x = positions_from_gps(rg, p["gps_smooth"])
        moving = np.r_[True, np.diff(x) > 1e-4]  # trazas detenidas (sin avance) se descartan
        if moving.sum() < 2:
            raise ValueError("El GPS no registra desplazamiento a lo largo del perfil.")
        if not moving.all():
            rg = take_traces(rg, np.flatnonzero(moving))
            x = x[moving]
    else:
        if not rg.distance_calibrated:
            raise ValueError(
                "La distancia no está calibrada (eje en número de traza). Use el modo «Por marcas» "
                "o indique las trazas por metro en Archivo → Encabezado."
            )
        x = np.asarray(rg.x_m, dtype=np.float64)
    out = resample_to_positions(rg, x, uniform_axis(float(x[0]), float(x[-1]), dx))
    return out.replace(distance_calibrated=True)


def _suggest_distance(rg: Radargram) -> dict[str, Any]:
    m = clean_marks(rg.marks)
    x = np.asarray(rg.x_m, dtype=np.float64)
    dx_now = float(np.median(np.diff(x))) if rg.n_traces > 1 else 0.0
    out: dict[str, Any] = {}
    if m.size >= 2:
        gap = float(np.median(np.diff(m)))
        if rg.distance_calibrated and dx_now > 0:
            spacing = round(gap * dx_now, 2)
        else:
            mpm = float(rg.header.get("rhf_mpm", 0) or 0)
            spacing = mpm if mpm > 0 else 1.0
        out.update(mode="marks", mark_spacing_m=spacing, dx_m=round(spacing / gap, 4))
    else:
        out["mode"] = "uniform"
    if rg.distance_calibrated and dx_now > 0:
        out["dx_m"] = round(dx_now, 4)
    return out


register(
    StepDef(
        id="distance",
        name="Normalización de distancia",
        category="Trazas y distancia",
        what=(
            "Asigna a cada traza su posición real y remuestrea el perfil a un espaciamiento "
            "constante. «Por GPS»: distancia recorrida según las posiciones GPS. «Por marcas»: las "
            "marcas de usuario se tomaron cada D metros y las trazas "
            "intermedias se reparten linealmente (corrige cambios de velocidad al caminar). "
            "«Paso constante»: solo cambia la densidad de trazas de un perfil ya calibrado."
        ),
        when=(
            "Perfiles adquiridos por tiempo (sin rueda odométrica) en los que se marcaron distancias "
            "conocidas; para unir o comparar perfiles con distinta densidad de trazas; antes de "
            "migración o de medir hipérbolas, que requieren distancia correcta."
        ),
        params=(
            ParamSpec(
                "mode", "Modo", "choice", "marks",
                choices=(
                    ("marks", "Por marcas de usuario"),
                    ("uniform", "Paso constante (perfil calibrado)"),
                    ("gps", "Por GPS (distancia recorrida)"),
                ),
                typical="Por marcas (adquisición por tiempo)",
                tooltip="Por marcas: posición a partir de las marcas tomadas en campo. Paso "
                "constante: interpola trazas a un nuevo espaciamiento.",
            ),
            ParamSpec(
                "mark_spacing_m", "Distancia entre marcas", "float", 1.0, unit="m",
                minimum=0.01, maximum=10000.0, step=0.1, decimals=2, typical="0,5 – 5 m",
                tooltip="Distancia real entre dos marcas consecutivas, medida en campo (cinta o "
                "estacas). Marcas dobles (muy cercanas) se ignoran.",
                visible_if=("mode", ("marks",)),
            ),
            ParamSpec(
                "first_mark_m", "Posición de la primera marca", "float", 0.0, unit="m",
                minimum=-100000.0, maximum=100000.0, step=0.5, decimals=2, typical="0 m",
                tooltip="Abscisa de la primera marca. Las trazas anteriores quedan con distancia "
                "negativa si el registro empezó antes de la marca.",
                visible_if=("mode", ("marks",)),
            ),
            ParamSpec(
                "gps_smooth", "Suavizado del GPS", "int", 5, unit="trazas", minimum=1, maximum=500, step=1,
                typical="5 – 20 trazas",
                tooltip="Promedio móvil de las posiciones antes de medir la distancia: evita que el "
                "ruido del GPS (y las trazas detenidas) alarguen el perfil.",
                visible_if=("mode", ("gps",)),
            ),
            ParamSpec(
                "dx_m", "Espaciamiento entre trazas", "float", 0.02, unit="m",
                minimum=0.001, maximum=100.0, step=0.005, decimals=4,
                typical="Antena 400 MHz: 0,02 – 0,05 m; 100 MHz: 0,1 – 0,25 m",
                tooltip="Distancia entre trazas del perfil resultante. Regla práctica: ≤ ¼ de la "
                "longitud de onda en el medio (λ = v / f) para no perder hipérbolas.",
            ),
        ),
        func=_run_distance,
        suggest=_suggest_distance,
        depth_ok=True,
    )
)


# --------------------------------------------------------------------------- recorte / inversión

def _run_profile_edit(rg: Radargram, p: dict[str, Any]) -> Radargram:
    x = np.asarray(rg.x_m, dtype=np.float64)
    x_end = p["x_end_m"] if p["x_end_m"] > p["x_start_m"] else np.inf
    if p["x_end_m"] != 0 and p["x_end_m"] <= p["x_start_m"]:
        raise ValueError("El final del recorte debe ser mayor que el inicio (o 0 = hasta el final).")
    idx = np.flatnonzero((x >= p["x_start_m"] - 1e-9) & (x <= x_end + 1e-9))
    if idx.size < 2:
        raise ValueError("El recorte en distancia deja menos de 2 trazas.")
    out = take_traces(rg, idx) if idx.size < rg.n_traces else rg

    if p["t_max_ns"] > 0:
        n = int(np.floor((p["t_max_ns"] - out.t0_ns) / out.dt_ns + 1e-9)) + 1
        if n < 2:
            raise ValueError("El recorte en tiempo deja menos de 2 muestras.")
        if n < out.n_samples:
            out = out.replace(data=np.ascontiguousarray(out.data[:n]))

    if p["reverse"]:
        xs = np.asarray(out.x_m, dtype=np.float64)
        rev = take_traces(out, np.arange(out.n_traces)[::-1])
        out = rev.replace(x_m=xs[0] + (xs[-1] - xs[::-1]))  # mismo rango, sentido opuesto

    if p["reset_origin"]:
        xs = np.asarray(out.x_m, dtype=np.float64)
        out = out.replace(x_m=xs - xs[0] + p["origin_m"])
    return out


register(
    StepDef(
        id="profile_edit",
        name="Recorte e inversión del perfil",
        category="Trazas y distancia",
        what=(
            "Recorta el perfil en distancia y en tiempo, invierte su sentido y redefine la abscisa "
            "inicial. No altera las amplitudes."
        ),
        when=(
            "Para eliminar tramos sin interés (arranque, giros, final detenido), quitar el tiempo "
            "profundo con solo ruido, y presentar perfiles levantados en sentidos opuestos con la "
            "misma orientación (p. ej. siempre de occidente a oriente)."
        ),
        params=(
            ParamSpec(
                "x_start_m", "Desde", "float", 0.0, unit="m",
                minimum=-100000.0, maximum=100000.0, step=0.5, decimals=2, typical="0 m",
                tooltip="Primera posición que se conserva (o n.º de traza si la distancia no está "
                "calibrada).",
            ),
            ParamSpec(
                "x_end_m", "Hasta", "float", 0.0, unit="m",
                minimum=-100000.0, maximum=100000.0, step=0.5, decimals=2, typical="0 = hasta el final",
                tooltip="Última posición que se conserva. 0 = hasta el final del perfil.",
            ),
            ParamSpec(
                "t_max_ns", "Tiempo máximo", "float", 0.0, unit="ns",
                minimum=0.0, maximum=100000.0, step=5.0, decimals=1, typical="0 = sin recorte",
                tooltip="Se descartan las muestras posteriores a este tiempo. 0 = sin recorte.",
            ),
            ParamSpec(
                "reverse", "Invertir sentido", "bool", False, typical="No",
                tooltip="Invierte el orden de las trazas (el final pasa a ser el inicio). Las "
                "marcas y el GPS se invierten con ellas.",
            ),
            ParamSpec(
                "reset_origin", "Redefinir abscisa inicial", "bool", False, typical="No",
                tooltip="Desplaza el eje de distancia para que la primera traza quede en la "
                "abscisa indicada (p. ej. el abscisado K0+120 del proyecto).",
            ),
            ParamSpec(
                "origin_m", "Abscisa inicial", "float", 0.0, unit="m",
                minimum=-1e7, maximum=1e7, step=1.0, decimals=2, typical="0 m",
                tooltip="Posición que tendrá la primera traza.",
                visible_if=("reset_origin", (True,)),
            ),
        ),
        func=_run_profile_edit,
    )
)
