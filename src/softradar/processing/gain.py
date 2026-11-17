"""Ganancias: AGC, SEC/exponencial, lineal, potencia de t y definida por puntos.

Todas las curvas se evalúan con t medido desde el tiempo cero (t < 0 → ganancia 1).
"""

from __future__ import annotations

import numpy as np
from scipy.ndimage import uniform_filter1d

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register

CAT = "Ganancias"


def _apply_curve(rg: Radargram, g: np.ndarray) -> Radargram:
    return rg.replace(data=(rg.data * g[:, None].astype(np.float32)))


def agc(data: np.ndarray, dt_ns: float, window_ns: float) -> np.ndarray:
    """Divide cada muestra por la amplitud RMS en una ventana móvil y conserva la escala global."""
    n = max(3, int(round(window_ns / dt_ns)))
    ms = uniform_filter1d(data.astype(np.float32) ** 2, size=n, axis=0, mode="nearest")
    rms = np.sqrt(np.clip(ms, 0, None))  # el filtro puede dar -0 por redondeo
    global_rms = float(np.sqrt(np.mean(data.astype(np.float64) ** 2))) or 1.0
    eps = 1e-3 * global_rms
    return (data / (rms + eps) * global_rms).astype(np.float32)


def sec_curve(t_ns: np.ndarray, rate: float, unit: str, v_m_ns: float, max_db: float) -> np.ndarray:
    """Ganancia exponencial (SEC): dB = tasa · profundidad (dB/m) o tasa · t (dB/ns), limitada."""
    t = np.clip(t_ns, 0, None)
    db = rate * (v_m_ns * t / 2.0) if unit == "db_m" else rate * t
    return 10.0 ** (np.minimum(db, max_db) / 20.0)


def linear_curve(t_ns: np.ndarray, slope: float) -> np.ndarray:
    return 1.0 + slope * np.clip(t_ns, 0, None)


def power_curve(t_ns: np.ndarray, power: float, dt_ns: float) -> np.ndarray:
    t = np.clip(t_ns, dt_ns, None)
    g = t**power
    return g / g[np.argmax(t_ns >= 0)] if np.any(t_ns >= 0) else g


def points_curve(t_ns: np.ndarray, points: list[list[float]]) -> np.ndarray:
    pts = np.asarray(points, dtype=np.float64)
    db = np.interp(t_ns, pts[:, 0], pts[:, 1])
    return 10.0 ** (db / 20.0)


# --- pasos registrados -------------------------------------------------------

register(
    StepDef(
        id="gain_agc",
        name="Ganancia AGC",
        category=CAT,
        what=(
            "Control automático de ganancia: iguala la amplitud dentro de una ventana móvil de "
            "tiempo, de modo que reflectores débiles y fuertes se vean con intensidad parecida."
        ),
        when=(
            "Para interpretación visual de reflectores profundos o débiles. No usar si se van a "
            "comparar amplitudes reales (atenuación, humedad, corrosión): destruye la amplitud relativa."
        ),
        params=(
            ParamSpec(
                "window_ns", "Ventana", "float", 20.0, unit="ns",
                minimum=0.5, maximum=1000.0, step=1.0, decimals=1,
                typical="5 – 10 períodos de la antena (400 MHz → 12 – 25 ns)",
                tooltip="Ancho de la ventana móvil en ns. Corta = ganancia muy agresiva y ruido "
                "realzado; larga = efecto más suave.",
            ),
        ),
        func=lambda rg, p: rg.replace(data=agc(rg.data, rg.dt_ns, p["window_ns"])),
        suggest=lambda rg: {"window_ns": 8000.0 / rg.antenna_mhz} if rg.antenna_mhz else {},
    )
)

register(
    StepDef(
        id="gain_sec",
        name="Ganancia SEC / exponencial",
        category=CAT,
        what=(
            "Compensa la atenuación del medio con una ganancia que crece exponencialmente con el "
            "tiempo o la profundidad (Spreading and Exponential Compensation)."
        ),
        when=(
            "Cuando se quiere conservar la amplitud relativa entre reflectores (a diferencia de AGC). "
            "La tasa debe aproximar la atenuación real del suelo: seco 0,5 – 3 dB/m, húmedo/arcilloso 5 – 30 dB/m."
        ),
        params=(
            ParamSpec(
                "rate_unit", "Unidad de la tasa", "choice", "db_m",
                choices=(("db_m", "dB/m (usa la velocidad del radargrama)"), ("db_ns", "dB/ns")),
                typical="dB/m", tooltip="dB/m convierte el tiempo a profundidad con la velocidad actual.",
            ),
            ParamSpec(
                "rate", "Tasa de atenuación", "float", 3.0, unit="dB/m o dB/ns",
                minimum=0.0, maximum=200.0, step=0.5, decimals=2,
                typical="1 – 10 dB/m (0,05 – 0,5 dB/ns)",
                tooltip="Ganancia añadida por metro de profundidad (o por ns de tiempo doble).",
            ),
            ParamSpec(
                "max_db", "Ganancia máxima", "float", 60.0, unit="dB",
                minimum=0.0, maximum=140.0, step=5.0, decimals=0, typical="40 – 80 dB",
                tooltip="Límite superior de la ganancia para no amplificar sin control el ruido profundo.",
            ),
        ),
        func=lambda rg, p: _apply_curve(
            rg, sec_curve(rg.t_ns, p["rate"], p["rate_unit"], rg.v_m_ns, p["max_db"])
        ),
    )
)

register(
    StepDef(
        id="gain_linear",
        name="Ganancia lineal",
        category=CAT,
        what="Multiplica cada muestra por 1 + a·t: la ganancia crece en línea recta con el tiempo.",
        when="Compensación suave de la divergencia geométrica en medios poco atenuantes.",
        params=(
            ParamSpec(
                "slope", "Pendiente (a)", "float", 0.05, unit="1/ns",
                minimum=0.0, maximum=10.0, step=0.01, decimals=3, typical="0,01 – 0,2 /ns",
                tooltip="Incremento de la ganancia por cada ns. Con a = 0,05 la amplitud a 100 ns se "
                "multiplica por 6.",
            ),
        ),
        func=lambda rg, p: _apply_curve(rg, linear_curve(rg.t_ns, p["slope"])),
    )
)

register(
    StepDef(
        id="gain_power",
        name="Ganancia t^potencia",
        category=CAT,
        what="Multiplica cada muestra por t^p (t en ns desde el tiempo cero).",
        when=(
            "Corrección de divergencia esférica: p ≈ 1 compensa la pérdida geométrica; p ≈ 2 añade "
            "algo de atenuación. Simple y conserva la amplitud relativa entre trazas."
        ),
        params=(
            ParamSpec(
                "power", "Exponente (p)", "float", 1.0, unit="adimensional", minimum=0.0, maximum=5.0, step=0.1,
                decimals=2, typical="1 – 2",
                tooltip="Exponente de t. 0 = sin ganancia.",
            ),
        ),
        func=lambda rg, p: _apply_curve(rg, power_curve(rg.t_ns, p["power"], rg.dt_ns)),
    )
)

register(
    StepDef(
        id="gain_points",
        name="Ganancia por puntos",
        category=CAT,
        what=(
            "Curva de ganancia definida por el usuario con puntos (tiempo, dB) unidos por tramos "
            "rectos; equivale a la ganancia manual de RADAN."
        ),
        when=(
            "Cuando ninguna curva automática se ajusta: se realza un intervalo concreto (p. ej. la "
            "zona de una tubería) sin saturar el resto. Dibuje los puntos en el editor."
        ),
        params=(
            ParamSpec(
                "points", "Puntos de ganancia", "points", [[0.0, 0.0], [100.0, 30.0]],
                unit="ns, dB", typical="0 dB arriba, 20 – 60 dB al fondo",
                tooltip="Pares (tiempo en ns, ganancia en dB). Clic en «Editar curva…» para "
                "dibujarlos sobre el radargrama.",
            ),
        ),
        func=lambda rg, p: _apply_curve(rg, points_curve(rg.t_ns, p["points"])),
        suggest=lambda rg: {"points": [[0.0, 0.0], [float(rg.t_ns[-1]), 30.0]]},
    )
)
