"""Filtro pasabanda Butterworth / FIR (fase cero) y espectro de amplitud."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import signal

from softradar.core.model import Radargram
from softradar.core.params import ParamSpec
from softradar.processing.base import StepDef, register


def _check_band(low_mhz: float, high_mhz: float, fs_mhz: float) -> tuple[float, float]:
    nyq = fs_mhz / 2.0
    low = max(0.0, low_mhz)
    high = high_mhz if 0 < high_mhz < nyq else 0.0
    if low >= nyq:
        raise ValueError(f"La frecuencia de corte inferior ({low} MHz) supera Nyquist ({nyq:.0f} MHz).")
    if high and low and high <= low:
        raise ValueError("La frecuencia de corte superior debe ser mayor que la inferior.")
    return low, high


def butterworth(
    data: np.ndarray, fs_mhz: float, low_mhz: float, high_mhz: float, order: int = 4
) -> np.ndarray:
    """Butterworth de fase cero (ida y vuelta, sosfiltfilt) a lo largo del tiempo."""
    low, high = _check_band(low_mhz, high_mhz, fs_mhz)
    if low and high:
        sos = signal.butter(order, [low, high], btype="bandpass", fs=fs_mhz, output="sos")
    elif high:
        sos = signal.butter(order, high, btype="lowpass", fs=fs_mhz, output="sos")
    elif low:
        sos = signal.butter(order, low, btype="highpass", fs=fs_mhz, output="sos")
    else:
        return data.copy()
    return signal.sosfiltfilt(sos, data, axis=0).astype(np.float32)


def fir(
    data: np.ndarray, fs_mhz: float, low_mhz: float, high_mhz: float, numtaps: int = 101
) -> np.ndarray:
    """FIR de fase lineal (ventana Hamming), centrado → fase cero."""
    low, high = _check_band(low_mhz, high_mhz, fs_mhz)
    numtaps = int(numtaps) | 1  # impar
    if low and high:
        h = signal.firwin(numtaps, [low, high], pass_zero="bandpass", fs=fs_mhz)
    elif high:
        h = signal.firwin(numtaps, high, pass_zero="lowpass", fs=fs_mhz)
    elif low:
        h = signal.firwin(numtaps, low, pass_zero="highpass", fs=fs_mhz)
    else:
        return data.copy()
    padded = np.pad(data, ((numtaps // 2, numtaps // 2), (0, 0)), mode="edge")
    out = signal.oaconvolve(padded, h[:, None], mode="valid", axes=0)
    return out.astype(np.float32)


def amplitude_spectrum(data: np.ndarray, dt_ns: float, max_traces: int = 1000) -> tuple[np.ndarray, np.ndarray]:
    """Espectro de amplitud medio (frecuencia en MHz, amplitud en dB normalizada a 0 dB)."""
    ntr = data.shape[1]
    step = max(1, ntr // max_traces)
    sub = data[:, ::step].astype(np.float64)
    sub = sub - sub.mean(axis=0, keepdims=True)
    n = sub.shape[0]
    win = np.hanning(n)[:, None]
    amp = np.abs(np.fft.rfft(sub * win, axis=0)).mean(axis=1)
    freq = np.fft.rfftfreq(n, d=dt_ns * 1e-3)  # d en µs → MHz
    amp_db = 20 * np.log10(amp / (amp.max() or 1.0) + 1e-12)
    return freq, amp_db


def _run(rg: Radargram, p: dict[str, Any]) -> Radargram:
    if p["kind"] == "butter":
        out = butterworth(rg.data, rg.fs_mhz, p["low_mhz"], p["high_mhz"], p["order"])
    else:
        out = fir(rg.data, rg.fs_mhz, p["low_mhz"], p["high_mhz"], p["numtaps"])
    return rg.replace(data=out)


def _suggest(rg: Radargram) -> dict[str, Any]:
    if not rg.antenna_mhz:
        return {}
    f = rg.antenna_mhz
    high = min(2.0 * f, 0.45 * rg.fs_mhz)
    return {"low_mhz": round(0.5 * f / 5) * 5 or 5.0, "high_mhz": round(high / 5) * 5}


register(
    StepDef(
        id="bandpass",
        name="Filtro pasabanda",
        category="Filtros de frecuencia",
        what=(
            "Conserva las frecuencias entre los cortes inferior y superior y atenúa el resto. "
            "Fase cero: no desplaza los reflectores en tiempo."
        ),
        when=(
            "Para quitar ruido de alta frecuencia (electrónico, «nieve») y restos de baja frecuencia. "
            "Revise el espectro: la banda útil suele ir de 0,5 a 2 veces la frecuencia central de la antena."
        ),
        params=(
            ParamSpec(
                "kind", "Tipo de filtro", "choice", "butter",
                choices=(("butter", "Butterworth (IIR)"), ("fir", "FIR (ventana Hamming)")),
                typical="Butterworth",
                tooltip="Butterworth: respuesta plana, pocas oscilaciones. FIR: fase lineal exacta y "
                "corte más controlable con muchos coeficientes.",
            ),
            ParamSpec(
                "low_mhz", "Corte inferior", "float", 100.0, unit="MHz",
                minimum=0.0, maximum=20000.0, step=5.0, decimals=1,
                typical="0,5 × frecuencia de antena (400 MHz → 200 MHz)",
                tooltip="Frecuencias por debajo se atenúan. 0 = sin corte inferior (pasabajos).",
            ),
            ParamSpec(
                "high_mhz", "Corte superior", "float", 800.0, unit="MHz",
                minimum=0.0, maximum=20000.0, step=5.0, decimals=1,
                typical="2 × frecuencia de antena (400 MHz → 800 MHz)",
                tooltip="Frecuencias por encima se atenúan. 0 = sin corte superior (pasaaltos). "
                "Debe ser menor que la mitad de la frecuencia de muestreo (Nyquist).",
            ),
            ParamSpec(
                "order", "Orden", "int", 4, minimum=1, maximum=10, typical="2 – 6",
                tooltip="Pendiente del corte. Mayor orden = corte más abrupto pero más oscilación "
                "(«ringing»). Al ser ida y vuelta, el orden efectivo se duplica.",
                visible_if=("kind", ("butter",)),
            ),
            ParamSpec(
                "numtaps", "Coeficientes", "int", 101, unit="muestras",
                minimum=11, maximum=2001, step=10, typical="51 – 301",
                tooltip="Longitud del filtro FIR (impar). Más coeficientes = corte más nítido, "
                "pero más cómputo y más efecto en los bordes.",
                visible_if=("kind", ("fir",)),
            ),
        ),
        func=_run,
        suggest=_suggest,
        notes="El espectro de frecuencias (panel inferior) muestra antes y después del flujo.",
    )
)
