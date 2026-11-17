"""Radargramas en texto (ASCII): matriz o tabla de tres columnas (distancia, tiempo, amplitud).

- Separador detectado: «;», tabulación, «,» o espacios. Coma decimal admitida (con «;» o tab).
- Líneas no numéricas al inicio se omiten; las de la forma ``# clave = valor`` se leen como
  metadatos (dt_ns, dx_m, t0_ns, antenna_mhz, v_m_ns), p. ej. las que escribe ``write_ascii``.
- Matriz: por defecto filas = muestras y columnas = trazas («traces_in_columns»).
- Tres columnas (x, t, amplitud) con una rejilla regular: se reconstruye la matriz.
Sin Qt.
"""

from __future__ import annotations

import io
import os
import re
from dataclasses import dataclass

import numpy as np

from softradar import APP_NAME, __version__
from softradar.core.model import Radargram, velocity_from_epsr

LAYOUTS = {
    "auto": "Automático",
    "traces_in_columns": "Matriz: filas = muestras, columnas = trazas",
    "traces_in_rows": "Matriz: filas = trazas, columnas = muestras",
    "xyz": "Tres columnas: distancia, tiempo, amplitud",
}


class AsciiError(ValueError):
    pass


@dataclass
class AsciiOptions:
    layout: str = "auto"
    dt_ns: float | None = None       # None = de los metadatos (o 0,1 ns)
    dx_m: float | None = None        # None = de los metadatos; 0 = sin calibrar
    t0_ns: float | None = None
    antenna_mhz: float | None = None


_META = re.compile(r"^\s*[#%;!]?\s*([A-Za-z_][\w ]*?)\s*[=:]\s*([-+0-9.,eE]+)\s*$")


def _sniff(lines: list[str]) -> tuple[str | None, bool]:
    sample = "\n".join(lines[:20])
    for sep in (";", "\t"):
        if sep in sample:
            return sep, True  # con «;» o tab, la coma es decimal
    if "," in sample:
        return ",", False
    return None, False  # espacios


def load_table(path: str | os.PathLike) -> tuple[np.ndarray, dict]:
    """Lee la tabla numérica y los metadatos ``clave = valor`` del encabezado."""
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        lines = f.read().splitlines()
    meta: dict[str, float] = {}
    body: list[str] = []
    for ln in lines:
        if not ln.strip():
            continue
        m = _META.match(ln)
        if m and not body:
            try:
                meta[m.group(1).strip().lower().replace(" ", "_")] = float(m.group(2).replace(",", "."))
                continue
            except ValueError:
                pass
        if not body and not re.match(r"^\s*[-+]?(\d|\.\d)", ln):
            continue  # títulos de columna u otro texto
        body.append(ln)
    if not body:
        raise AsciiError("El archivo no contiene una tabla numérica.")
    sep, comma = _sniff(body)
    text = "\n".join(body)
    if comma:
        text = text.replace(",", ".")
    try:
        arr = np.loadtxt(io.StringIO(text), delimiter=sep, ndmin=2, dtype=np.float64)
    except ValueError as exc:
        raise AsciiError(f"No se pudo leer la tabla: filas con distinto número de columnas o texto ({exc}).") from exc
    if not np.all(np.isfinite(arr)):
        raise AsciiError("La tabla contiene valores no numéricos o infinitos.")
    return arr, meta


def _grid_from_xyz(arr: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    xs = np.unique(np.round(arr[:, 0], 6))
    ts = np.unique(np.round(arr[:, 1], 6))
    if xs.size * ts.size != arr.shape[0]:
        raise AsciiError("Las tres columnas no forman una rejilla regular (distancia × tiempo).")
    ix = np.searchsorted(xs, np.round(arr[:, 0], 6))
    it = np.searchsorted(ts, np.round(arr[:, 1], 6))
    data = np.zeros((ts.size, xs.size), dtype=np.float32)
    data[it, ix] = arr[:, 2]
    return data, xs, ts


def read_ascii(path: str | os.PathLike, opts: AsciiOptions | None = None) -> list[Radargram]:
    path = os.fspath(path)
    o = opts or AsciiOptions()
    arr, meta = load_table(path)
    layout = o.layout
    if layout == "auto":
        layout = "xyz" if arr.shape[1] == 3 and arr.shape[0] > 50 else "traces_in_columns"
    warnings: list[str] = []
    if layout == "xyz":
        if arr.shape[1] != 3:
            raise AsciiError("El formato de tres columnas requiere exactamente 3 columnas.")
        data, xs, ts = _grid_from_xyz(arr)
        dt = float(np.median(np.diff(ts))) if ts.size > 1 else 1.0
        x, t0, calibrated = xs.astype(np.float64), float(ts[0]), True
    else:
        data = arr if layout == "traces_in_columns" else arr.T
        dt = o.dt_ns or meta.get("dt_ns") or meta.get("dt")
        if not dt:
            dt = 0.1
            warnings.append("Sin intervalo de muestreo en el archivo: se asume 0,1 ns (corríjalo en el "
                            "diálogo de importación o en Archivo → Encabezado).")
        dx = o.dx_m if o.dx_m is not None else meta.get("dx_m", meta.get("dx", 0.0))
        calibrated = bool(dx and dx > 0)
        x = np.arange(data.shape[1]) * (dx if calibrated else 1.0) + meta.get("x0_m", 0.0)
        t0 = o.t0_ns if o.t0_ns is not None else meta.get("t0_ns", 0.0)
    if data.shape[0] < 4 or data.shape[1] < 1:
        raise AsciiError(f"Tabla demasiado pequeña ({data.shape[0]} muestras × {data.shape[1]} trazas): "
                         "revise la orientación.")
    ant = o.antenna_mhz or meta.get("antenna_mhz")
    v = meta.get("v_m_ns") or velocity_from_epsr(9.0)
    header = {"format": "ASCII", "layout": layout, "meta": meta, "warnings": warnings, "n_traces": data.shape[1]}
    header["summary"] = [
        ("Archivo", os.path.basename(path)), ("Formato", f"Texto (ASCII) — {LAYOUTS[layout]}"),
        ("Muestras por traza", str(data.shape[0])), ("Número de trazas", str(data.shape[1])),
        ("Intervalo de muestreo", f"{dt:.4f} ns".replace(".", ",")),
        ("Distancia", "calibrada" if calibrated else "número de traza"),
        ("Metadatos", ", ".join(f"{k} = {v:g}" for k, v in meta.items()) or "—"),
    ] + [("Advertencia", w) for w in warnings]
    return [Radargram(data=np.ascontiguousarray(data, dtype=np.float32), dt_ns=float(dt), x_m=x,
                      t0_ns=float(t0), v_m_ns=float(v), antenna_mhz=ant, distance_calibrated=calibrated,
                      header=header, source_path=path)]


def write_ascii(path: str | os.PathLike, rg: Radargram, excel_es: bool = True,
                layout: str = "traces_in_columns") -> None:
    """Matriz con metadatos «# clave = valor» (relectura exacta con ``read_ascii``)."""
    sep = ";" if excel_es else ","
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# {APP_NAME} {__version__} — {os.path.basename(rg.source_path)}\n")
        y0 = rg.y0
        if rg.is_depth:
            f.write(f"# dz_m = {rg.dz_m:.6g}\n# z0_m = {y0:.6g}\n")
        else:
            f.write(f"# dt_ns = {rg.dt_ns:.6g}\n# t0_ns = {y0:.6g}\n")
        if rg.distance_calibrated and rg.n_traces > 1:
            f.write(f"# dx_m = {float(np.median(np.diff(rg.x_m))):.6g}\n# x0_m = {float(rg.x_m[0]):.6g}\n")
        if rg.antenna_mhz:
            f.write(f"# antenna_mhz = {rg.antenna_mhz:g}\n")
        f.write(f"# v_m_ns = {rg.v_m_ns:.6g}\n")
        m = rg.data if layout == "traces_in_columns" else rg.data.T
        buf = io.StringIO()
        np.savetxt(buf, m, fmt="%.6g", delimiter=sep)
        txt = buf.getvalue()
        f.write(txt.replace(".", ",") if excel_es else txt)
