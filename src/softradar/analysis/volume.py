"""Rejillas de perfiles paralelos → volumen 3D y cortes en tiempo/profundidad (time slices). Sin Qt.

Dos geometrías:
- **Rejilla local**: líneas paralelas separadas ``line_spacing_m``; la línea k está en
  y = y0 + k·Δy. En levantamientos en zigzag las líneas impares se recorrieron en sentido
  contrario y se invierten. Cada línea puede tener un desplazamiento inicial en x.
- **GPS**: cada traza tiene E/N (CTM12); los cortes se interpolan sobre una rejilla regular
  y se enmascaran las celdas lejos de cualquier traza.

Un corte resume una ventana vertical (centro ± espesor/2) con un atributo por traza
(|amplitud| media, RMS o envolvente media) y luego se interpola en planta.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.interpolate import griddata
from scipy.signal import hilbert
from scipy.spatial import cKDTree

from softradar.core.model import Radargram

ATTRIBUTES = {"abs_mean": "Amplitud absoluta media", "rms": "Amplitud RMS", "envelope": "Envolvente media"}


@dataclass
class GridLayout:
    line_spacing_m: float = 0.5
    first_y_m: float = 0.0
    zigzag: bool = False
    x_offsets_m: list[float] = field(default_factory=list)  # desplazamiento inicial por línea (opcional)


@dataclass
class Volume:
    """Volumen regular: ``data`` (n_y_vertical, n_lineas_y, n_x). Eje vertical en ns o m."""
    data: np.ndarray
    x_m: np.ndarray
    y_m: np.ndarray
    v_axis: np.ndarray
    v_label: str
    v_unit: str
    line_y_m: np.ndarray                 # posición de cada perfil original
    names: list[str]
    origin_e: float = float("nan")       # esquina (x=0, y=0) en CTM12, si se georreferenció
    origin_n: float = float("nan")
    azimuth_deg: float = 0.0             # rumbo del eje x (grados desde el norte, horario)

    @property
    def georeferenced(self) -> bool:
        return bool(np.isfinite(self.origin_e))

    def to_en(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Coordenadas locales → CTM12 (x a lo largo del rumbo; y a 90° a la izquierda)."""
        a = np.radians(self.azimuth_deg)
        ex, nx = np.sin(a), np.cos(a)            # vector unitario de x
        ey, ny = -np.cos(a), np.sin(a)           # y: 90° antihorario respecto de x
        return self.origin_e + x * ex + y * ey, self.origin_n + x * nx + y * ny


def _common_vertical(rgs: list[Radargram]) -> tuple[np.ndarray, str, str]:
    if len({rg.domain for rg in rgs}) != 1:
        raise ValueError("Todos los perfiles deben estar en el mismo dominio (tiempo o profundidad).")
    dy = min(rg.dy for rg in rgs)
    top = max(rg.y_axis[0] for rg in rgs)
    bot = min(rg.y_axis[-1] for rg in rgs)
    if bot <= top:
        raise ValueError("Los perfiles no comparten un intervalo vertical común (revise el tiempo cero).")
    axis = top + np.arange(int(np.floor((bot - top) / dy + 1e-9)) + 1) * dy
    return axis, rgs[0].y_label, rgs[0].y_unit


def build_volume(rgs: list[Radargram], layout: GridLayout, dx_m: float, names: list[str] | None = None,
                 dy_m: float | None = None) -> Volume:
    """Volumen de una rejilla local. ``dx_m``: paso a lo largo de las líneas; ``dy_m``: paso entre
    líneas en el volumen (por defecto la separación de las líneas; menor = interpola entre ellas)."""
    if len(rgs) < 2:
        raise ValueError("Se requieren al menos 2 perfiles paralelos.")
    for rg in rgs:
        if not rg.distance_calibrated:
            raise ValueError(f"El perfil {rg.source_path or '?'} no tiene distancia calibrada.")
    vaxis, vlabel, vunit = _common_vertical(rgs)
    xs = []
    for k, rg in enumerate(rgs):
        x = np.asarray(rg.x_m, dtype=np.float64) - float(rg.x_m[0])
        if layout.zigzag and k % 2 == 1:
            x = x.max() - x[::-1]
        off = layout.x_offsets_m[k] if k < len(layout.x_offsets_m) else 0.0
        xs.append(x + off)
    x0 = min(x.min() for x in xs)
    x1 = max(x.max() for x in xs)
    xg = x0 + np.arange(int(np.floor((x1 - x0) / dx_m + 1e-9)) + 1) * dx_m
    nl = len(rgs)
    line_y = layout.first_y_m + layout.line_spacing_m * np.arange(nl)
    lines = np.full((vaxis.size, nl, xg.size), np.nan, dtype=np.float32)
    for k, rg in enumerate(rgs):
        d = rg.data[:, ::-1] if (layout.zigzag and k % 2 == 1) else rg.data
        x = xs[k]
        # vertical: al eje común; horizontal: a la rejilla x (NaN fuera del tramo recorrido)
        yv = rg.y_axis
        dv = np.empty((vaxis.size, d.shape[1]), dtype=np.float32)
        for j in range(d.shape[1]):
            dv[:, j] = np.interp(vaxis, yv, d[:, j])
        order = np.argsort(x)
        xo = x[order]
        inside = (xg >= xo[0]) & (xg <= xo[-1])
        frac = np.interp(xg[inside], xo, np.arange(xo.size, dtype=np.float64))
        i0 = np.clip(np.floor(frac).astype(int), 0, xo.size - 2) if xo.size > 1 else np.zeros_like(frac, int)
        w = (frac - i0).astype(np.float32)
        dvo = dv[:, order]
        if xo.size > 1:
            lines[:, k, inside] = dvo[:, i0] * (1 - w) + dvo[:, i0 + 1] * w
        else:
            lines[:, k, inside] = dvo[:, :1]
    if dy_m is None or dy_m >= layout.line_spacing_m:
        yg, data = line_y, lines
    else:
        yg = line_y[0] + np.arange(int(np.floor((line_y[-1] - line_y[0]) / dy_m + 1e-9)) + 1) * dy_m
        data = np.empty((vaxis.size, yg.size, xg.size), dtype=np.float32)
        kf = np.interp(yg, line_y, np.arange(nl, dtype=np.float64))
        k0 = np.clip(np.floor(kf).astype(int), 0, nl - 2)
        wk = (kf - k0).astype(np.float32)[None, :, None]
        data[:] = lines[:, k0, :] * (1 - wk) + lines[:, k0 + 1, :] * wk
    return Volume(data, xg, yg, vaxis, vlabel, vunit, line_y, list(names or [rg.source_path for rg in rgs]))


def _attr(window: np.ndarray, attr: str, axis: int = 0) -> np.ndarray:
    if attr == "abs_mean":
        return np.nanmean(np.abs(window), axis=axis)
    if attr == "rms":
        return np.sqrt(np.nanmean(window.astype(np.float64) ** 2, axis=axis))
    if attr == "envelope":
        w = np.nan_to_num(window.astype(np.float64))
        return np.mean(np.abs(hilbert(w, axis=axis)), axis=axis)
    raise ValueError(attr)


def window_indices(axis: np.ndarray, center: float, thickness: float) -> slice:
    step = axis[1] - axis[0] if axis.size > 1 else 1.0
    i0 = int(np.clip(np.floor((center - thickness / 2 - axis[0]) / step), 0, axis.size - 1))
    i1 = int(np.clip(np.ceil((center + thickness / 2 - axis[0]) / step) + 1, i0 + 1, axis.size))
    return slice(i0, i1)


def volume_slice(vol: Volume, center: float, thickness: float, attr: str = "abs_mean") -> np.ndarray:
    """Corte (n_y, n_x) del volumen; NaN donde no hay datos."""
    sl = window_indices(vol.v_axis, center, thickness)
    win = vol.data[sl]
    if attr != "envelope":
        out = _attr(win, attr)
    else:
        # la envolvente necesita contexto vertical: se calcula en la traza completa y luego se promedia
        env = np.abs(hilbert(np.nan_to_num(vol.data.astype(np.float64)), axis=0))
        out = env[sl].mean(axis=0)
        out[np.all(np.isnan(win), axis=0)] = np.nan
    return out.astype(np.float32)


# --------------------------------------------------------------------------------- rejilla por GPS

@dataclass
class GpsSliceGrid:
    e0: float
    n0: float
    cell_m: float
    shape: tuple[int, int]               # (n_n, n_e)

    def axes(self) -> tuple[np.ndarray, np.ndarray]:
        return self.e0 + np.arange(self.shape[1]) * self.cell_m, self.n0 + np.arange(self.shape[0]) * self.cell_m


def gps_slice(rgs: list[Radargram], center: float, thickness: float, attr: str, cell_m: float,
              max_dist_m: float) -> tuple[np.ndarray, GpsSliceGrid]:
    """Corte interpolado en CTM12 a partir de perfiles con GPS (cualquier geometría)."""
    from softradar.export.crs import to_crs

    pts, vals = [], []
    for rg in rgs:
        if rg.gps is None:
            raise ValueError(f"El perfil {rg.source_path or '?'} no tiene GPS.")
        sl = window_indices(rg.y_axis, center, thickness)
        if attr == "envelope":
            v = np.abs(hilbert(rg.data.astype(np.float64), axis=0))[sl].mean(axis=0)
        else:
            v = _attr(rg.data[sl], attr)
        e, n, _, _ = to_crs(rg.gps.lon, rg.gps.lat, "ctm12")
        pts.append(np.column_stack([e, n]))
        vals.append(v)
    P = np.vstack(pts)
    V = np.concatenate(vals)
    e0, n0 = np.floor(P.min(axis=0) / cell_m) * cell_m
    e1, n1 = P.max(axis=0)
    ne, nn = int((e1 - e0) / cell_m) + 2, int((n1 - n0) / cell_m) + 2
    grid = GpsSliceGrid(float(e0), float(n0), float(cell_m), (nn, ne))
    E, N = np.meshgrid(*grid.axes())
    # Coordenadas locales: con E/N de ~5·10⁶ m y trazas a centímetros, la triangulación de Qhull
    # pierde precisión y desplaza los valores entre líneas.
    Pl = P - (e0, n0)
    El, Nl = E - e0, N - n0
    Z = griddata(Pl, V, (El, Nl), method="linear")
    near = griddata(Pl, V, (El, Nl), method="nearest")
    Z = np.where(np.isnan(Z), near, Z)
    dist, _ = cKDTree(Pl).query(np.column_stack([El.ravel(), Nl.ravel()]))
    dist = dist.reshape(Z.shape)
    # Celdas atravesadas por una traza: valor medido. En el borde de la envolvente convexa los puntos
    # casi colineales de una línea forman triángulos degenerados y la interpolación lineal falla.
    on_line = dist < 0.5 * cell_m
    Z[on_line] = near[on_line]
    Z[dist > max_dist_m] = np.nan
    return Z.astype(np.float32), grid


# -------------------------------------------------------------------------------------- exportación

def world_file(path: str, x0: float, y_top: float, cell_x: float, cell_y: float) -> None:
    """Archivo de mundo (.pgw/.tfw) para una imagen alineada con los ejes E/N (centro del píxel)."""
    with open(path, "w", encoding="ascii") as f:
        f.write(f"{cell_x:.6f}\n0.0\n0.0\n{-cell_y:.6f}\n{x0 + cell_x / 2:.6f}\n{y_top - cell_y / 2:.6f}\n")


def slice_rgba(z: np.ndarray, cmap: str = "viridis", clip_pct: float = 99.0) -> np.ndarray:
    """Imagen RGBA (filas = norte hacia arriba) con transparencia donde no hay datos."""
    from matplotlib import colormaps

    finite = z[np.isfinite(z)]
    lo, hi = (np.percentile(finite, 100 - clip_pct), np.percentile(finite, clip_pct)) if finite.size else (0, 1)
    norm = np.clip((z - lo) / max(hi - lo, 1e-12), 0, 1)
    rgba = (colormaps[cmap](np.nan_to_num(norm)) * 255).astype(np.uint8)
    rgba[~np.isfinite(z), 3] = 0
    return rgba[::-1]


def export_slice_png(path: str, z: np.ndarray, x_axis: np.ndarray, y_axis: np.ndarray, cmap: str = "viridis",
                     clip_pct: float = 99.0, georef: tuple[float, float, float] | None = None) -> None:
    """PNG del corte (1 píxel por celda). ``georef`` = (E0, N0, celda) escribe además el .pgw."""
    from PIL import Image

    Image.fromarray(slice_rgba(z, cmap, clip_pct), "RGBA").save(path)
    if georef is not None:
        e0, n0, cell = georef
        world_file(path[:-4] + ".pgw", e0, n0 + cell * z.shape[0], cell, cell)


def export_slices_kmz(path: str, slices: list[tuple[str, np.ndarray]], grid: GpsSliceGrid, cmap: str = "viridis",
                      clip_pct: float = 99.0) -> None:
    """Cortes como GroundOverlay en Google Earth (geometría WGS84; la rejilla está en CTM12)."""
    import io
    import zipfile
    from html import escape

    from PIL import Image

    from softradar.export.crs import from_crs

    ee, nn = grid.axes()
    lon, lat = from_crs([ee[0], ee[-1] + grid.cell_m, ee[0], ee[-1] + grid.cell_m],
                        [nn[0], nn[0], nn[-1] + grid.cell_m, nn[-1] + grid.cell_m], 9377)
    west, east, south, north = lon.min(), lon.max(), lat.min(), lat.max()
    kml = ['<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
           "<name>Cortes SoftRadar</name>"]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for k, (name, z) in enumerate(slices):
            buf = io.BytesIO()
            Image.fromarray(slice_rgba(z, cmap, clip_pct), "RGBA").save(buf, "PNG")
            img = f"cortes/corte_{k:03d}.png"
            zf.writestr(img, buf.getvalue())
            kml.append(f"<GroundOverlay><name>{escape(name)}</name><visibility>{1 if k == 0 else 0}</visibility>"
                       f"<Icon><href>{img}</href></Icon><LatLonBox><north>{north:.9f}</north><south>{south:.9f}</south>"
                       f"<east>{east:.9f}</east><west>{west:.9f}</west></LatLonBox></GroundOverlay>")
        kml.append("</Document></kml>")
        zf.writestr("doc.kml", "".join(kml))


def local_slice_to_en(vol: Volume, z: np.ndarray, cell_m: float | None = None) -> tuple[np.ndarray, GpsSliceGrid]:
    """Remuestrea un corte de rejilla local (rotada) a una rejilla CTM12 alineada con E/N."""
    if not vol.georeferenced:
        raise ValueError("Georreferencie la rejilla (esquina y rumbo) para exportar en coordenadas.")
    X, Y = np.meshgrid(vol.x_m, vol.y_m)
    E, N = vol.to_en(X, Y)
    ok = np.isfinite(z)
    if ok.sum() < 3:
        raise ValueError("El corte no tiene datos suficientes.")
    cell = cell_m or float(min(np.diff(vol.x_m).mean(), np.diff(vol.y_m).mean() if vol.y_m.size > 1 else 1e9))
    P = np.column_stack([E[ok], N[ok]])
    e0, n0 = np.floor(P.min(axis=0) / cell) * cell
    e1, n1 = P.max(axis=0)
    grid = GpsSliceGrid(float(e0), float(n0), cell, (int((n1 - n0) / cell) + 2, int((e1 - e0) / cell) + 2))
    GE, GN = np.meshgrid(*grid.axes())
    Z = griddata(P - (e0, n0), z[ok], (GE - e0, GN - n0), method="linear")  # local: ver gps_slice
    return Z.astype(np.float32), grid
