"""SEG-Y (rev 0/1/2) propio: lector y escritor. Sin segyio ni obspy (LGPL).

Lector: encabezado textual de 3200 bytes (EBCDIC o ASCII), binario de 400 bytes y trazas con
encabezado de 240 bytes. Formatos de muestra 1 (IBM float), 2 (int32), 3 (int16), 5 (IEEE float)
y 8 (int8). Detecta orden de bytes inverso (little-endian) por el código de formato.

Intervalo de muestreo en GPR: el campo estándar está en µs, insuficiente para 0,1 ns; los
programas de GPR suelen guardar **picosegundos**. ``dt_unit="auto"`` asume ps (y lo advierte);
también se puede forzar "ps", "ns" o "us". El usuario puede corregirlo en Archivo → Encabezado.

Coordenadas (encabezado de traza, bytes 72/76 con escalar en 70): unidades 2 = segundos de arco,
3 = grados decimales → GPS WGS84; 1 = longitud (sistema desconocido) → solo distancia acumulada.
"""

from __future__ import annotations

import logging
import os

import numpy as np

from softradar import APP_NAME, __version__
from softradar.core.model import GpsTrack, Radargram, velocity_from_epsr

log = logging.getLogger(__name__)
TEXT, BIN, TRH = 3200, 400, 240
FORMATS = {1: 4, 2: 4, 3: 2, 5: 4, 8: 1}
FORMAT_NAMES = {1: "IBM float 32", 2: "entero 32 bits", 3: "entero 16 bits", 5: "IEEE float 32", 8: "entero 8 bits"}


class SegyError(ValueError):
    pass


def ibm_to_float(u: np.ndarray) -> np.ndarray:
    """IBM System/360 float de 32 bits (como uint32) → float32."""
    u = u.astype(np.uint32)
    sign = np.where(u >> 31, -1.0, 1.0)
    exp = ((u >> 24) & 0x7F).astype(np.int32) - 64
    mant = (u & 0x00FFFFFF).astype(np.float64) / 16777216.0
    return (sign * mant * np.power(16.0, exp)).astype(np.float32)


def float_to_ibm(x: np.ndarray) -> np.ndarray:
    """float → IBM float 32 (uint32). Usado en pruebas."""
    x = np.asarray(x, dtype=np.float64)
    out = np.zeros(x.shape, dtype=np.uint32)
    nz = x != 0
    a = np.abs(x[nz])
    exp = np.floor(np.log(a) / np.log(16.0)).astype(np.int64) + 1
    mant = a / np.power(16.0, exp)
    fix = mant >= 1.0
    exp[fix] += 1
    mant[fix] /= 16
    m = np.round(mant * 16777216.0).astype(np.uint64)
    over = m >= 16777216
    m[over] //= 16
    exp[over] += 1
    out[nz] = (((x[nz] < 0).astype(np.uint64) << 31) | ((exp + 64).astype(np.uint64) << 24) | m).astype(np.uint32)
    return out


def _decode_text(b: bytes) -> str:
    if b[:1] == b"\xc3" or sum(1 for c in b[:80] if c >= 0x80) > 20:
        txt = b.decode("cp500", errors="replace")
    else:
        txt = b.decode("latin-1", errors="replace")
    return "\n".join(txt[i:i + 80].rstrip() for i in range(0, len(txt), 80)).strip()


def _scaled(v: np.ndarray, s: np.ndarray) -> np.ndarray:
    s = s.astype(np.float64)
    f = np.where(s > 0, s, np.where(s < 0, -1.0 / np.where(s == 0, 1, s), 1.0))
    return v.astype(np.float64) * f


def read_segy(path: str | os.PathLike, dt_unit: str = "auto") -> list[Radargram]:
    path = os.fspath(path)
    with open(path, "rb") as f:
        raw = f.read()
    if len(raw) < TEXT + BIN + TRH:
        raise SegyError("Archivo demasiado corto para ser SEG-Y.")
    text = _decode_text(raw[:TEXT])
    order = ">"
    fmt = int(np.frombuffer(raw, ">i2", 1, TEXT + 24)[0])
    if fmt not in FORMATS:
        fmt_le = int(np.frombuffer(raw, "<i2", 1, TEXT + 24)[0])
        if fmt_le in FORMATS:
            order, fmt = "<", fmt_le
        else:
            raise SegyError(f"Código de formato de muestra no soportado: {fmt}.")
    b = lambda off, t="i2": np.frombuffer(raw, order + t, 1, TEXT + off)[0]  # noqa: E731
    dt_raw = int(b(16, "u2"))
    ns = int(b(20, "u2"))
    n_ext = max(0, int(b(304, "i2"))) if int(b(300, "u2")) >= 0x0100 else 0
    data_start = TEXT + BIN + n_ext * TEXT
    if ns == 0:  # algunos archivos solo lo indican en cada traza
        ns = int(np.frombuffer(raw, order + "u2", 1, data_start + 114)[0])
    if not 4 <= ns <= 65535:
        raise SegyError(f"Muestras por traza fuera de rango: {ns}.")
    if dt_raw == 0:
        dt_raw = int(np.frombuffer(raw, order + "u2", 1, data_start + 116)[0])
    item = FORMATS[fmt]
    tlen = TRH + ns * item
    ntr = (len(raw) - data_start) // tlen
    if ntr < 1:
        raise SegyError("El archivo no contiene trazas completas.")
    warnings = []
    if (len(raw) - data_start) % tlen:
        warnings.append(f"Se descartan {(len(raw) - data_start) % tlen} bytes finales.")
    blk = np.frombuffer(raw, np.uint8, ntr * tlen, data_start).reshape(ntr, tlen)
    th = blk[:, :TRH].copy()
    samples = blk[:, TRH:].copy()
    if fmt == 1:
        data = ibm_to_float(samples.view(order + "u4").reshape(ntr, ns))
    else:
        dt_np = {2: "i4", 3: "i2", 5: "f4", 8: "i1"}[fmt]
        data = samples.view(order + dt_np if item > 1 else dt_np).reshape(ntr, ns).astype(np.float32)
    data = np.ascontiguousarray(data.T)

    unit = dt_unit
    if unit == "auto":
        unit = "ps"
        warnings.append(f"Intervalo de muestreo {dt_raw} interpretado en picosegundos (convención GPR): "
                        f"Δt = {dt_raw / 1000:g} ns. Corríjalo en Archivo → Encabezado si no corresponde.")
    dt = dt_raw * {"ps": 1e-3, "ns": 1.0, "us": 1e3}[unit]
    if dt <= 0:
        raise SegyError("Intervalo de muestreo nulo en el encabezado.")

    hv = lambda off, t: th[:, off:off + {"i2": 2, "i4": 4}[t]].copy().view(order + t).ravel()  # noqa: E731
    scalco = hv(70, "i2")
    sx, sy = _scaled(hv(72, "i4"), scalco), _scaled(hv(76, "i4"), scalco)
    counit = int(hv(88, "i2")[0])
    elev = _scaled(hv(44, "i4"), hv(68, "i2"))
    gps = None
    x = np.arange(ntr, dtype=np.float64)
    calibrated = False
    if np.any(sx != 0) or np.any(sy != 0):
        if counit in (2, 3):
            lon, lat = (sx / 3600.0, sy / 3600.0) if counit == 2 else (sx, sy)
            gps = GpsTrack(lon=lon, lat=lat, elev_m=elev if np.any(elev != 0) else np.full(ntr, np.nan))
            from softradar.export.crs import to_crs

            e, n, _, _ = to_crs(lon, lat, "utm")
            x = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(e), np.diff(n)))])
        else:
            x = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(sx), np.diff(sy)))])
            if counit not in (0, 1):
                warnings.append(f"Unidad de coordenadas {counit} no reconocida; se usa la distancia acumulada.")
            elif np.any(sy != 0):  # X e Y: coordenadas planas reales (solo X = distancia del perfil)
                warnings.append("Coordenadas proyectadas de sistema desconocido: solo se usa la distancia "
                                "acumulada (georreferencie el perfil para exportar coordenadas).")
        calibrated = bool(x[-1] > 0 and np.all(np.diff(x) >= 0))
        if not calibrated:
            x = np.arange(ntr, dtype=np.float64)
    for w in warnings:
        log.warning(w)
    header = {"format": "SEG-Y", "text": text, "sample_format": fmt, "byte_order": order, "dt_raw": dt_raw,
              "dt_unit": unit, "warnings": warnings, "file_size": len(raw), "n_traces": ntr}
    header["summary"] = [
        ("Archivo", os.path.basename(path)), ("Formato", f"SEG-Y ({FORMAT_NAMES[fmt]}, "
                                                        f"{'big' if order == '>' else 'little'}-endian)"),
        ("Muestras por traza", str(ns)), ("Número de trazas", str(ntr)),
        ("Intervalo de muestreo", f"{dt:.4f} ns".replace(".", ",") + f" (campo = {dt_raw} {unit})"),
        ("Ventana de tiempo", f"{dt * (ns - 1):.1f} ns".replace(".", ",")),
        ("Coordenadas", {0: "ninguna", 1: "longitud", 2: "segundos de arco", 3: "grados"}.get(counit, str(counit))
         if np.any(sx != 0) else "ninguna"),
        ("Encabezado textual", text[:300] + ("…" if len(text) > 300 else "")),
    ] + [("Advertencia", w) for w in warnings]
    return [Radargram(data=data, dt_ns=float(dt), x_m=x, v_m_ns=velocity_from_epsr(9.0), antenna_mhz=None,
                      distance_calibrated=calibrated, gps=gps, header=header, source_path=path)]


def write_segy(path: str | os.PathLike, rg: Radargram, sample_format: int = 5, text: str = "",
               little_endian: bool = False) -> None:
    """SEG-Y rev 1 con Δt en picosegundos (convención GPR). Coordenadas en segundos de arco si hay GPS;
    si no, la distancia del perfil en X (unidad longitud, escala 1 mm)."""
    if rg.is_depth:
        raise SegyError("SEG-Y se exporta en tiempo: desactive la conversión a profundidad.")
    o = "<" if little_endian else ">"
    ns, ntr = rg.data.shape
    lines = text.splitlines() or [
        f"{APP_NAME} {__version__} - SEG-Y REV1 - GPR",
        f"ARCHIVO ORIGEN: {os.path.basename(rg.source_path)}",
        f"MUESTRAS {ns}  TRAZAS {ntr}  DT {rg.dt_ns:.4f} NS (CAMPO DT EN PICOSEGUNDOS)",
        f"TIEMPO DE LA PRIMERA MUESTRA {rg.t0_ns:.3f} NS",
        f"FRECUENCIA DE ANTENA {rg.antenna_mhz or 0:g} MHZ  VELOCIDAD {rg.v_m_ns:.4f} M/NS",
    ]
    txt = "".join(f"C{i + 1:2d} {ln}"[:80].ljust(80) for i, ln in enumerate(lines[:40])).ljust(TEXT)
    binh = bytearray(BIN)
    dt_ps = int(round(rg.dt_ns * 1000))
    if not 0 < dt_ps <= 65535:
        raise SegyError("El intervalo de muestreo no cabe en el campo de 16 bits (en ps).")
    for off, t, v in ((12, "i2", 1), (16, "u2", dt_ps), (20, "u2", ns), (24, "i2", sample_format), (28, "i2", 1),
                      (54, "i2", 1), (300, "u2", 0x0100), (302, "i2", 1)):
        binh[off:off + np.dtype(t).itemsize] = np.array([v], o + t).tobytes()
    th = np.zeros((ntr, TRH), np.uint8)

    def put(off, t, vals):
        th[:, off:off + np.dtype(t).itemsize] = np.asarray(vals).astype(o + t).view(np.uint8).reshape(ntr, -1)

    put(0, "i4", np.arange(1, ntr + 1))
    put(28, "i2", np.ones(ntr))
    put(114, "u2", np.full(ntr, ns))
    put(116, "u2", np.full(ntr, dt_ps))
    put(108, "i2", np.full(ntr, int(round(rg.t0_ns))))  # retardo de registro (ns, informativo)
    if rg.gps is not None:
        put(70, "i2", np.full(ntr, -1000))
        put(72, "i4", np.round(rg.gps.lon * 3600 * 1000))
        put(76, "i4", np.round(rg.gps.lat * 3600 * 1000))
        put(88, "i2", np.full(ntr, 2))
        el = np.nan_to_num(rg.gps.elev_m, nan=0.0)
        put(68, "i2", np.full(ntr, -100))
        put(44, "i4", np.round(el * 100))
    else:
        put(70, "i2", np.full(ntr, -1000))
        put(72, "i4", np.round(np.asarray(rg.x_m) * 1000))
        put(88, "i2", np.full(ntr, 1))
    d = rg.data.T.astype(np.float64)
    if sample_format == 1:
        samples = float_to_ibm(d).astype(o + "u4")
    elif sample_format == 5:
        samples = d.astype(o + "f4")
    elif sample_format in (2, 3):
        lim = 2_000_000_000 if sample_format == 2 else 32000
        peak = float(np.max(np.abs(d))) or 1.0
        samples = np.round(d / peak * lim).astype(o + ("i4" if sample_format == 2 else "i2"))
    else:
        raise SegyError(f"Formato de escritura no soportado: {sample_format}")
    samples = np.ascontiguousarray(samples)
    with open(path, "wb") as f:
        f.write(txt.encode("latin-1", errors="replace"))
        f.write(bytes(binh))
        body = np.concatenate([th, samples.view(np.uint8).reshape(ntr, -1)], axis=1)
        f.write(body.tobytes())
