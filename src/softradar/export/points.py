"""Exportación de picks e hipérbolas: CSV, KMZ (Google Earth) y DXF (AutoCAD). Sin Qt.

Sistemas (ver export/crs.py): CSV y DXF en CTM12 por defecto; KMZ siempre en WGS84 (lo exige
KML) con las coordenadas CTM12 o UTM como atributos de cada punto.
"""

from __future__ import annotations

import csv
import io
import os
import re
import zipfile
from dataclasses import dataclass
from html import escape

import numpy as np

from softradar import APP_NAME, __version__
from softradar.analysis.picks import PointRecord
from softradar.core.model import Radargram
from softradar.export.crs import WGS84, axis_names, crs_name, to_crs

KIND_ES = {"points": "Objeto puntual", "horizon": "Horizonte", "hyperbola": "Hipérbola"}


@dataclass
class ExportResult:
    path: str
    n_points: int
    crs: str = ""
    warnings: tuple[str, ...] = ()


def _num(v, decimals: int, comma: bool) -> str:
    if v is None or (isinstance(v, float) and not np.isfinite(v)):
        return ""
    s = f"{float(v):.{decimals}f}"
    return s.replace(".", ",") if comma else s


def _has_coords(recs: list[PointRecord]) -> bool:
    return bool(recs) and all(r.lon is not None for r in recs)


# ---------------------------------------------------------------------------------------- CSV

def export_csv(path: str, recs: list[PointRecord], crs: str = "ctm12", add_wgs84: bool = False,
               excel_es: bool = True) -> ExportResult:
    """CSV con una fila por punto. ``excel_es``: separador «;» y coma decimal (Excel es-CO)."""
    sep, comma = (";", True) if excel_es else (",", False)
    coords = _has_coords(recs)
    warnings = []
    header = ["Capa", "Tipo", "N.º", "Traza", "Distancia (m)", "Tiempo (ns)", "Profundidad (m)",
              "Amplitud", "Velocidad (m/ns)"]
    xs = ys = None
    epsg = 0
    if coords:
        lon = np.array([r.lon for r in recs])
        lat = np.array([r.lat for r in recs])
        xs, ys, epsg, _name = to_crs(lon, lat, crs)
        ax = axis_names(epsg)
        header += [f"{ax[0]} [EPSG:{epsg}]", f"{ax[1]} [EPSG:{epsg}]", "Elevación terreno (m)", "Cota (m)"]
        if add_wgs84 and epsg != WGS84:
            header += ["Longitud WGS84", "Latitud WGS84"]
    else:
        warnings.append("El perfil no tiene coordenadas (GPS o georreferenciación): se exportan solo "
                        "distancia, tiempo y profundidad.")
    header.append("Nota")
    cdec = 8 if epsg == WGS84 else 3
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=sep)
        w.writerow(header)
        for i, r in enumerate(recs):
            row = [r.layer, KIND_ES.get(r.kind, r.kind), r.index, r.trace + 1, _num(r.x_m, 3, comma),
                   _num(r.t_ns, 2, comma), _num(r.z_m, 3, comma), _num(r.amplitude, 1, comma),
                   _num(r.v_m_ns, 4, comma)]
            if coords:
                row += [_num(xs[i], cdec, comma), _num(ys[i], cdec, comma), _num(r.elev_m, 2, comma),
                        _num(r.cota_m, 3, comma)]
                if add_wgs84 and epsg != WGS84:
                    row += [_num(r.lon, 8, comma), _num(r.lat, 8, comma)]
            row.append(r.note)
            w.writerow(row)
    return ExportResult(path, len(recs), crs_name(epsg) if epsg else "", tuple(warnings))


def export_track_csv(path: str, rg: Radargram, crs: str = "ctm12", excel_es: bool = True) -> ExportResult:
    """Posición de cada traza del perfil (requiere coordenadas)."""
    if rg.gps is None:
        raise ValueError("El perfil no tiene coordenadas: cargue el GPS o georreferencie el perfil.")
    sep, comma = (";", True) if excel_es else (",", False)
    xs, ys, epsg, name = to_crs(rg.gps.lon, rg.gps.lat, crs)
    ax = axis_names(epsg)
    cdec = 8 if epsg == WGS84 else 3
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=sep)
        w.writerow(["Traza", "Distancia (m)", f"{ax[0]} [EPSG:{epsg}]", f"{ax[1]} [EPSG:{epsg}]", "Elevación (m)"])
        for i in range(rg.n_traces):
            w.writerow([i + 1, _num(rg.x_m[i], 3, comma), _num(xs[i], cdec, comma), _num(ys[i], cdec, comma),
                        _num(rg.gps.elev_m[i], 2, comma)])
    return ExportResult(path, rg.n_traces, name)


# ---------------------------------------------------------------------------------------- KMZ

def _kml_color(hex_rgb: str, alpha: str = "ff") -> str:
    h = hex_rgb.lstrip("#")
    return f"{alpha}{h[4:6]}{h[2:4]}{h[0:2]}".lower()


def _fmt(v, d: int) -> str:
    return "—" if v is None else f"{float(v):,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def export_kmz(path: str, recs: list[PointRecord], rg: Radargram, attr_crs: str = "ctm12",
               layer_colors: dict[str, str] | None = None, title: str = "") -> ExportResult:
    """KMZ: geometría en WGS84 (estándar KML); CTM12 o UTM como atributos de cada punto."""
    if rg.gps is None or not _has_coords(recs) and recs:
        raise ValueError("El perfil no tiene coordenadas: cargue el GPS o georreferencie el perfil.")
    colors = dict(layer_colors or {})
    colors.setdefault("Hipérbolas", "#000000")
    title = title or os.path.splitext(os.path.basename(rg.source_path))[0] or APP_NAME
    ax_x = ax_y = None
    epsg = 0
    if recs:
        ax_x, ax_y, epsg, _ = to_crs([r.lon for r in recs], [r.lat for r in recs], attr_crs)
    an = axis_names(epsg) if epsg else ("", "")
    out = io.StringIO()
    out.write('<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2">\n<Document>\n')
    out.write(f"<name>{escape(title)}</name>\n<description>{escape(APP_NAME)} {__version__}. "
              f"Atributos en {escape(crs_name(epsg) if epsg else '')}</description>\n")
    out.write('<Style id="perfil"><LineStyle><color>ff00a5ff</color><width>3</width></LineStyle></Style>\n')
    for name, col in colors.items():
        sid = _style_id(name)
        out.write(f'<Style id="{sid}"><IconStyle><color>{_kml_color(col)}</color><scale>0.9</scale>'
                  '<Icon><href>http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png</href></Icon>'
                  f'</IconStyle><LineStyle><color>{_kml_color(col)}</color><width>2</width></LineStyle></Style>\n')
    # perfil
    out.write("<Folder><name>Perfil</name><Placemark><name>" + escape(title) + "</name>"
              "<styleUrl>#perfil</styleUrl><LineString><tessellate>1</tessellate><coordinates>")
    step = max(1, rg.n_traces // 2000)
    out.write(" ".join(f"{lo:.8f},{la:.8f},0" for lo, la in zip(rg.gps.lon[::step], rg.gps.lat[::step], strict=True)))
    out.write("</coordinates></LineString></Placemark></Folder>\n")
    # puntos por capa
    by_layer: dict[str, list[int]] = {}
    for i, r in enumerate(recs):
        by_layer.setdefault(r.layer, []).append(i)
    for lname, idx in by_layer.items():
        sid = _style_id(lname) if lname in colors else "perfil"
        out.write(f"<Folder><name>{escape(lname)}</name>\n")
        kinds = {recs[i].kind for i in idx}
        if kinds == {"horizon"} and len(idx) > 1:
            out.write(f"<Placemark><name>{escape(lname)}</name><styleUrl>#{sid}</styleUrl><LineString>"
                      "<tessellate>1</tessellate><coordinates>")
            out.write(" ".join(f"{recs[i].lon:.8f},{recs[i].lat:.8f},0" for i in idx))
            out.write("</coordinates></LineString></Placemark>\n")
        for i in idx:
            r = recs[i]
            rows = [("Capa", r.layer), ("Tipo", KIND_ES.get(r.kind, r.kind)), ("Distancia", f"{_fmt(r.x_m, 2)} m"),
                    ("Profundidad", f"{_fmt(r.z_m, 2)} m"), ("Cota", f"{_fmt(r.cota_m, 2)} m"),
                    ("Velocidad", f"{_fmt(r.v_m_ns, 4)} m/ns"),
                    (an[0], _fmt(ax_x[i], 3 if epsg != WGS84 else 8)),
                    (an[1], _fmt(ax_y[i], 3 if epsg != WGS84 else 8)), ("Nota", r.note or "—")]
            table = "".join(f"<tr><td><b>{escape(k)}</b></td><td>{escape(str(v))}</td></tr>" for k, v in rows)
            ext = "".join(f'<Data name="{escape(k)}"><value>{escape(str(v))}</value></Data>' for k, v in rows)
            out.write(f"<Placemark><name>{escape(r.layer)} {r.index} – z {_fmt(r.z_m, 2)} m</name>"
                      f"<description><![CDATA[<table>{table}</table><p>Sistema: {escape(crs_name(epsg))}</p>]]>"
                      f"</description><ExtendedData>{ext}</ExtendedData><styleUrl>#{sid}</styleUrl>"
                      f"<Point><coordinates>{r.lon:.8f},{r.lat:.8f},0</coordinates></Point></Placemark>\n")
        out.write("</Folder>\n")
    out.write("</Document>\n</kml>\n")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("doc.kml", out.getvalue())
    return ExportResult(path, len(recs), crs_name(epsg) if epsg else crs_name(WGS84))


def _style_id(name: str) -> str:
    return "s_" + re.sub(r"[^A-Za-z0-9_]", "_", name)


# ---------------------------------------------------------------------------------------- DXF

def _dxf_layer(name: str) -> str:
    return "SR_" + (re.sub(r'[<>/\\":;?*|=`,\s]+', "_", name).strip("_").upper() or "CAPA")


def export_dxf(path: str, recs: list[PointRecord], rg: Radargram, mode: str = "plan", crs: str = "ctm12",
               text_height: float = 0.0, layer_colors: dict[str, str] | None = None) -> ExportResult:
    """DXF en planta (coordenadas del sistema elegido, CTM12 por defecto) o en sección.

    Planta: X/Y = Este/Norte; Z = cota (si hay elevación) o −profundidad.
    Sección: X = distancia a lo largo del perfil; Y = −profundidad (terreno en Y = 0).
    """
    import ezdxf
    from ezdxf import colors as dxfcolors

    if mode not in ("plan", "section"):
        raise ValueError(mode)
    warnings = []
    doc = ezdxf.new("R2010", setup=True)
    doc.header["$INSUNITS"] = 6  # metros
    msp = doc.modelspace()
    layer_colors = dict(layer_colors or {})
    layer_colors.setdefault("Hipérbolas", "#000000")

    def ensure_layer(name: str, hex_rgb: str = "#808080") -> str:
        lname = _dxf_layer(name)
        if lname not in doc.layers:
            h = hex_rgb.lstrip("#")
            la = doc.layers.add(lname)
            la.rgb = (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        return lname

    title = os.path.splitext(os.path.basename(rg.source_path))[0] or "perfil"
    epsg = 0
    if mode == "plan":
        if rg.gps is None:
            raise ValueError("El DXF en planta requiere coordenadas: cargue el GPS o georreferencie el perfil "
                             "(o exporte en sección).")
        tx, ty, epsg, _ = to_crs(rg.gps.lon, rg.gps.lat, crs)
        if epsg == WGS84:
            warnings.append("DXF en grados (WGS84): AutoCAD espera coordenadas planas; se recomienda CTM12.")
        h = text_height or (0.5 if epsg != WGS84 else 5e-6)
        lp = ensure_layer("PERFIL", "#ffa500")
        step = max(1, rg.n_traces // 5000)
        msp.add_lwpolyline(list(zip(tx[::step], ty[::step], strict=True)), dxfattribs={"layer": lp})
        msp.add_text(title, height=h * 1.5, dxfattribs={"layer": lp}).set_placement((tx[0], ty[0]))
        if recs:
            px, py, _, _ = to_crs([r.lon for r in recs], [r.lat for r in recs], crs)
        else:
            px = py = np.zeros(0)
        pz = np.array([r.cota_m if r.cota_m is not None else -r.z_m for r in recs])
    else:
        h = text_height or 0.1
        lp = ensure_layer("PERFIL", "#ffa500")
        x0, x1 = float(np.min(rg.x_m)), float(np.max(rg.x_m))
        msp.add_line((x0, 0), (x1, 0), dxfattribs={"layer": lp})
        msp.add_text(f"{title} (sección; Y = −profundidad)", height=h * 1.5,
                     dxfattribs={"layer": lp}).set_placement((x0, h))
        px = np.array([r.x_m for r in recs])
        py = np.array([-r.z_m for r in recs])
        pz = np.zeros(len(recs))

    by_layer: dict[str, list[int]] = {}
    for i, r in enumerate(recs):
        by_layer.setdefault(r.layer, []).append(i)
    for lname, idx in by_layer.items():
        dl = ensure_layer(lname, layer_colors.get(lname, "#808080"))
        dt = ensure_layer(lname + "_TEXTO", layer_colors.get(lname, "#808080"))
        if all(recs[i].kind == "horizon" for i in idx) and len(idx) > 1:
            pts = [(px[i], py[i], pz[i]) for i in idx]
            msp.add_polyline3d(pts, dxfattribs={"layer": dl}) if mode == "plan" else \
                msp.add_lwpolyline([(p[0], p[1]) for p in pts], dxfattribs={"layer": dl})
        for i in idx:
            r = recs[i]
            msp.add_point((px[i], py[i], pz[i]), dxfattribs={"layer": dl})
            label = f"{r.layer} {r.index}: z={r.z_m:.2f} m".replace(".", ",")
            msp.add_text(label, height=h, dxfattribs={"layer": dt, "color": dxfcolors.BYLAYER}
                         ).set_placement((px[i] + h * 0.5, py[i] + h * 0.5))
    doc.saveas(path)
    return ExportResult(path, len(recs), crs_name(epsg) if epsg else "Sección (distancia, −profundidad)",
                        tuple(warnings))
