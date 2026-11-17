"""Fase 3 (sin Qt): hipérbolas, migración, profundidad, picking, CRS, CSV/KMZ/DXF y proyecto."""

import csv
import math
import shutil
import xml.etree.ElementTree as ET
import zipfile

import numpy as np
import pytest

from softradar.analysis.georef import LineGeoref, length_mismatch, track_from_line
from softradar.analysis.hyperbola import HyperbolaFitError, fit_hyperbola, hyperbola_time, mean_velocity
from softradar.analysis.picks import PickSet, make_pick, records, remove_nearest
from softradar.core.model import GpsTrack
from softradar.core.synthetic import SyntheticSpec, make_synthetic
from softradar.export.crs import from_crs, to_crs, utm_epsg
from softradar.export.points import export_csv, export_dxf, export_kmz, export_track_csv
from softradar.export.project import (
    Project,
    ProjectError,
    apply_overrides,
    load_project,
    save_project,
)
from softradar.io.demo import write_demo_dzt
from softradar.processing.base import get_step
from softradar.processing.depth import depth_of_time
from softradar.processing.flow import Flow, FlowRunner, StepConfig

BOGOTA = (-74.0817, 4.6097)
BOGOTA_CTM12 = (4_880_061.56, 2_067_458.02)


def diffraction(v=0.1, depth=0.8, x0=3.0, n=300, dx=0.02):
    return make_synthetic(SyntheticSpec(n_traces=n, n_samples=400, dt_ns=0.1, v_m_ns=v, dx_m=dx,
                                        t_direct_ns=0.0, direct_amp=0.0, hyperbolas=[(x0, depth, 1.0)],
                                        layers=[]))


# --- hipérbolas ---------------------------------------------------------------------

@pytest.mark.parametrize("r", [0.0, 0.1])
def test_fit_hyperbola_exact(r):
    x = np.linspace(1.5, 4.5, 30)
    t = hyperbola_time(x, 3.0, 14.0, 0.09, r)
    h = fit_hyperbola(x, t, radius_m=r)
    assert h.x0_m == pytest.approx(3.0, abs=1e-4) and h.t0_ns == pytest.approx(14.0, abs=1e-3)
    assert h.v_m_ns == pytest.approx(0.09, rel=1e-4) and h.rms_ns < 1e-3
    assert h.depth_m == pytest.approx(0.09 * 14.0 / 2) and h.epsr == pytest.approx((0.299792458 / 0.09) ** 2)


def test_fit_hyperbola_on_synthetic_radargram():
    rg = diffraction(v=0.1, depth=0.8)
    xs, ts = [], []
    for tr in range(110, 191, 4):  # una rama a cada lado del ápice (x = 3 m)
        t_exp = hyperbola_time(rg.x_m[tr], 3.0, 16.0, 0.1)
        i = int(round(t_exp / rg.dt_ns))
        seg = np.abs(rg.data[i - 5:i + 6, tr])
        xs.append(rg.x_m[tr])
        ts.append((i - 5 + int(np.argmax(seg))) * rg.dt_ns)
    h = fit_hyperbola(xs, ts)
    assert h.v_m_ns == pytest.approx(0.1, rel=0.03) and h.depth_m == pytest.approx(0.8, rel=0.03)


@pytest.mark.parametrize("x,t,msg", [
    ([1, 2], [5, 6], "al menos 3"),
    ([1, 1, 1], [5, 6, 7], "distintas posiciones"),
    ([1, 2, 3], [-1, 2, 3], "tiempo cero"),
    ([1, 2, 3], [20.2, 3, 20.2], None),      # válida (v ≈ 0,1 m/ns): ápice en el centro
    ([1, 2, 3], [3, 5, 3.0], "abierta hacia abajo"),
])
def test_fit_hyperbola_errors(x, t, msg):
    if msg is None:
        assert fit_hyperbola(x, t).x0_m == pytest.approx(2.0, abs=1e-3)
    else:
        with pytest.raises(HyperbolaFitError, match=msg):
            fit_hyperbola(x, t)


def test_mean_velocity_weights_by_quality():
    from softradar.analysis.hyperbola import Hyperbola
    hs = [Hyperbola(0, 10, 0.10, rms_ns=0.05), Hyperbola(1, 10, 0.12, rms_ns=0.5)]
    vm, sd = mean_velocity(hs)
    assert 0.10 < vm < 0.101 and sd > 0


# --- migración ----------------------------------------------------------------------

def _focus(d):
    e = d.astype(float) ** 2
    return e[150:171, 135:166].sum() / e.sum()  # ±1 ns y ±0,3 m alrededor del ápice (16 ns, 3 m)


@pytest.mark.parametrize("sid", ["migration_kirchhoff", "migration_stolt"])
def test_migration_focuses_at_correct_velocity(sid):
    rg = diffraction()
    st = get_step(sid)
    f = {v: _focus(st.apply(rg, {**st.defaults(rg), "v_m_ns": v}).data) for v in (0.08, 0.1, 0.12)}
    assert f[0.1] > 4 * _focus(rg.data)
    assert f[0.1] > f[0.08] and f[0.1] > f[0.12]
    out = st.apply(rg, {**st.defaults(rg), "v_m_ns": 0.1})
    j, i = np.unravel_index(np.argmax(np.abs(out.data)), out.data.shape)
    assert abs(i - 150) <= 1 and abs(out.t_ns[j] - 16.0) <= 0.5


@pytest.mark.parametrize("sid", ["migration_kirchhoff", "migration_stolt"])
def test_migration_requirements(sid):
    rg = diffraction(n=50)
    with pytest.raises(ValueError, match="calibrada"):
        get_step(sid).apply(rg.replace(distance_calibrated=False), {"v_m_ns": 0.1})
    x = rg.x_m.copy()
    x[25:] += 0.5
    with pytest.raises(ValueError, match="Normalización de distancia"):
        get_step(sid).apply(rg.replace(x_m=x), {"v_m_ns": 0.1})


def test_migration_keeps_samples_before_time_zero():
    rg = diffraction(n=60)
    rg = rg.replace(t0_ns=-2.0)
    out = get_step("migration_stolt").apply(rg, {"v_m_ns": 0.1})
    assert np.array_equal(out.data[:20], rg.data[:20])


# --- profundidad --------------------------------------------------------------------------

def test_depth_of_time_layers():
    layers = [[0.0, 0.12], [20.0, 0.06]]
    z = depth_of_time(np.array([0, 10, 20, 30]), layers)
    assert np.allclose(z, [0, 0.6, 1.2, 1.5])


def test_depth_conversion_constant_and_layers():
    rg = make_synthetic(SyntheticSpec(n_traces=20, n_samples=600, dt_ns=0.1, t_direct_ns=0.0, direct_amp=0.0,
                                      hyperbolas=[], layers=[(20.0, 1.0), (40.0, 1.0)]))
    st = get_step("depth_conversion")
    out = st.apply(rg, {"mode": "constant", "v_m_ns": 0.1, "dz_m": 0.005, "z_max_m": 0})
    assert out.is_depth and out.y_label == "Profundidad (m)"
    peaks = out.z_m[np.argsort(np.abs(out.data[:, 0]))[-1]]
    assert peaks == pytest.approx(1.0, abs=0.01) or peaks == pytest.approx(2.0, abs=0.01)
    lay = st.apply(rg, {"mode": "layers", "layers": [[0, 0.1], [30, 0.05]], "dz_m": 0.005, "z_max_m": 0})
    env = np.abs(lay.data[:, 0])
    # reflector a 40 ns: 1,5 m (30 ns a 0,1) + 0,25 m (10 ns a 0,05) = 1,75 m
    k = np.argmax(env * (lay.z_m > 1.3))
    assert lay.z_m[k] == pytest.approx(1.75, abs=0.01)
    with pytest.raises(ValueError):
        lay.t_ns  # noqa: B018 — en profundidad no hay eje de tiempo


def test_time_steps_rejected_after_depth_conversion():
    rg = make_synthetic(SyntheticSpec(n_traces=30))
    flow = Flow([StepConfig("depth_conversion", get_step("depth_conversion").defaults(rg)),
                 StepConfig("stack", {"mode": "block", "n_traces": 2})])
    assert FlowRunner().run(rg, flow).is_depth  # los pasos de trazas sí se admiten
    flow.steps.append(StepConfig("gain_sec", get_step("gain_sec").defaults(rg)))
    with pytest.raises(ValueError, match="antes de «Conversión a profundidad»"):
        FlowRunner().run(rg, flow)


# --- picking --------------------------------------------------------------------------

def layered(gps=False):
    rg = make_synthetic(SyntheticSpec(n_traces=100, n_samples=400, dt_ns=0.1, t_direct_ns=0.0, direct_amp=0.0,
                                      hyperbolas=[], layers=[(15.0, 1.0)]))
    if gps:
        n = rg.n_traces
        lon, lat = np.full(n, BOGOTA[0]), BOGOTA[1] + np.arange(n) * 0.02 / 111_000
        rg = rg.replace(gps=GpsTrack(lon=lon, lat=lat, elev_m=np.full(n, 2600.0)))
    return rg


def test_pick_snaps_to_peak_and_depth_follows_velocity():
    rg = layered()
    p = make_pick(rg, 0.5, 14.6, snap="abs")
    assert p.t_ns == pytest.approx(15.0, abs=rg.dt_ns) and p.trace == 25
    assert make_pick(rg, 0.5, 14.6, snap="none").t_ns == pytest.approx(14.6, abs=1e-9)
    assert p.depth(0.1) == pytest.approx(0.75, abs=0.01) and p.depth(0.08) == pytest.approx(0.6, abs=0.01)


def test_pickset_layers_roundtrip_and_remove():
    ps = PickSet()
    ps.add_layer("Tubería")
    assert ps.add_layer("Tubería", "horizon").name == "Tubería 2"
    rg = layered()
    for x in (1.0, 0.2, 0.6):
        ps.active_layer().picks.append(make_pick(rg, x, 15.0))
    assert [p.x_m for p in ps.active_layer().sorted_picks()] == pytest.approx([0.2, 0.6, 1.0])
    ps2 = PickSet.from_dict(ps.to_dict())
    assert ps2.to_dict() == ps.to_dict()
    gone = remove_nearest(ps.active_layer(), 0.61, 15.1, False, 0.1, tol_x=0.05, tol_y=1.0)
    assert gone is not None and len(ps.active_layer().picks) == 2
    assert remove_nearest(ps.active_layer(), 5.0, 15.0, False, 0.1, 0.05, 1.0) is None


# --- CRS y georreferenciación ------------------------------------------------------------------

def test_ctm12_control_point_and_roundtrip():
    e, n, epsg, name = to_crs(*BOGOTA, "ctm12")
    assert epsg == 9377 and "CTM12" in name
    assert e[0] == pytest.approx(BOGOTA_CTM12[0], abs=0.01) and n[0] == pytest.approx(BOGOTA_CTM12[1], abs=0.01)
    lon, lat = from_crs(e, n, 9377)
    e2, n2, _, _ = to_crs(lon, lat, "ctm12")
    assert abs(e2[0] - e[0]) < 1e-3 and abs(n2[0] - n[0]) < 1e-3


def test_utm_zone_auto():
    assert utm_epsg(*BOGOTA) == 32618
    assert utm_epsg(-75.5, -0.5) == 32718
    x, y, epsg, _ = to_crs(*BOGOTA, "utm")
    assert epsg == 32618 and 600_000 < x[0] < 610_000  # 0,92° al este del meridiano −75°


def test_manual_georef_line():
    rg = layered()  # 100 trazas × 0,02 m = 1,98 m
    e0, n0 = BOGOTA_CTM12
    g = LineGeoref("ctm12", e0, n0, e0, n0 + 1.98, elev1_m=2600.0, elev2_m=2601.98)
    tr = track_from_line(rg, g)
    e, n, _, _ = to_crs(tr.lon, tr.lat, "ctm12")
    assert np.allclose(e, e0, atol=1e-3) and np.allclose(n - n0, rg.x_m - rg.x_m[0], atol=1e-3)
    assert tr.elev_m[-1] == pytest.approx(2601.98)
    assert length_mismatch(rg, g) == pytest.approx(0.0, abs=1e-9)
    g2 = LineGeoref("wgs84", BOGOTA[0], BOGOTA[1], BOGOTA[0], BOGOTA[1] + 1e-5)
    assert track_from_line(rg, g2).lat[0] == pytest.approx(BOGOTA[1])


# --- exportaciones ---------------------------------------------------------------------------

def _recs(gps=True):
    rg = layered(gps=gps)
    ps = PickSet()
    ps.add_layer("Tubería")
    ps.active_layer().picks += [make_pick(rg, 0.4, 15.0), make_pick(rg, 1.2, 15.0)]
    ps.add_layer("Capa A", "horizon")
    ps.active_layer().picks += [make_pick(rg, x, 15.0) for x in (0.1, 0.9, 1.7)]
    from softradar.analysis.hyperbola import Hyperbola
    return rg, records(ps, rg, [Hyperbola(1.0, 12.0, 0.1, label="H1")])


def test_records_with_gps():
    rg, recs = _recs()
    assert len(recs) == 6 and recs[-1].layer == "Hipérbolas" and recs[-1].z_m == pytest.approx(0.6)
    assert recs[0].lon == pytest.approx(BOGOTA[0]) and recs[0].cota_m == pytest.approx(2600 - recs[0].z_m)


def test_csv_excel_ctm12(tmp_path):
    _rg, recs = _recs()
    res = export_csv(str(tmp_path / "p.csv"), recs, crs="ctm12", add_wgs84=True)
    with open(res.path, encoding="utf-8-sig") as f:
        rows = list(csv.reader(f, delimiter=";"))
    h = rows[0]
    assert "Este (m) [EPSG:9377]" in h and "Longitud WGS84" in h and len(rows) == 7
    e = float(rows[1][h.index("Este (m) [EPSG:9377]")].replace(",", "."))
    assert e == pytest.approx(BOGOTA_CTM12[0], abs=0.05)
    assert "," in rows[1][h.index("Profundidad (m)")]  # coma decimal


def test_csv_without_coordinates_warns(tmp_path):
    _rg, recs = _recs(gps=False)
    res = export_csv(str(tmp_path / "p.csv"), recs, excel_es=False)
    assert res.warnings and "coordenadas" in res.warnings[0]
    with open(res.path, encoding="utf-8-sig") as f:
        h = next(csv.reader(f))
    assert not any("EPSG" in c for c in h)


def test_track_csv(tmp_path):
    rg, _ = _recs()
    res = export_track_csv(str(tmp_path / "t.csv"), rg, crs="utm")
    assert res.n_points == 100 and "32618" in res.crs
    with pytest.raises(ValueError):
        export_track_csv(str(tmp_path / "x.csv"), layered(gps=False))


def test_kmz_wgs84_geometry_ctm12_attributes(tmp_path):
    rg, recs = _recs()
    res = export_kmz(str(tmp_path / "p.kmz"), recs, rg, layer_colors={"Tubería": "#ff0000"})
    with zipfile.ZipFile(res.path) as z:
        root = ET.fromstring(z.read("doc.kml"))
    ns = {"k": "http://www.opengis.net/kml/2.2"}
    pts = root.findall(".//k:Point/k:coordinates", ns)
    assert len(pts) == 6
    lon, lat, _ = (float(v) for v in pts[0].text.split(","))
    assert lon == pytest.approx(BOGOTA[0], abs=1e-6) and lat == pytest.approx(BOGOTA[1], abs=1e-4)
    data = {d.get("name"): d.find("k:value", ns).text for d in root.findall(".//k:Data", ns)[:9]}
    assert float(data["Este (m)"].replace(".", "").replace(",", ".")) == pytest.approx(BOGOTA_CTM12[0], abs=0.05)
    assert root.find(".//k:Style[@id='s_Tuber_a']/k:IconStyle/k:color", ns).text == "ff0000ff"
    with pytest.raises(ValueError):
        export_kmz(str(tmp_path / "x.kmz"), [], layered(gps=False))


def test_dxf_plan_ctm12_and_section(tmp_path):
    import ezdxf
    rg, recs = _recs()
    res = export_dxf(str(tmp_path / "plan.dxf"), recs, rg, mode="plan",
                     layer_colors={"Tubería": "#ff0000"})
    doc = ezdxf.readfile(res.path)
    assert doc.header["$INSUNITS"] == 6 and "SR_TUBERÍA" in doc.layers and "SR_PERFIL" in doc.layers
    pts = [p for p in doc.modelspace().query("POINT")]
    assert len(pts) == 6
    x, y, z = pts[0].dxf.location
    assert x == pytest.approx(BOGOTA_CTM12[0], abs=0.05) and z == pytest.approx(recs[0].cota_m, abs=1e-6)
    assert len(doc.modelspace().query("POLYLINE")) == 1  # horizonte 3D
    sec = export_dxf(str(tmp_path / "sec.dxf"), recs, layered(gps=False), mode="section")
    sp = list(ezdxf.readfile(sec.path).modelspace().query("POINT"))
    assert sp[0].dxf.location[1] == pytest.approx(-recs[0].z_m)
    with pytest.raises(ValueError, match="georreferencie"):
        export_dxf(str(tmp_path / "x.dxf"), recs, layered(gps=False), mode="plan")


# --- proyecto ------------------------------------------------------------------------------

def _project_with_source(tmp_path):
    src = tmp_path / "campo" / "L001.DZT"
    src.parent.mkdir()
    write_demo_dzt(src, n_traces=60)
    ps = PickSet()
    ps.add_layer("Tubería")
    proj = Project(source_path=str(src), overrides={"v_m_ns": 0.09}, flow={"version": 1, "steps": [
        {"step": "dewow", "params": {"mode": "wow", "window_ns": 3.0}, "enabled": True}]},
        picks=ps.to_dict(), hyperbolas=[{"x0_m": 1.0, "t0_ns": 10.0, "v_m_ns": 0.09}],
        georef=LineGeoref("ctm12", 1, 2, 3, 4).to_dict(), display={"colormap": "Gris"})
    return src, proj


def test_project_roundtrip_and_relocation(tmp_path):
    src, proj = _project_with_source(tmp_path)
    p = tmp_path / "campo" / "estudio.srproj"
    save_project(str(p), proj)
    lp = load_project(str(p))
    assert lp.source == str(src) and not lp.warnings
    assert lp.project.overrides == {"v_m_ns": 0.09} and lp.project.picks["layers"][0]["name"] == "Tubería"
    assert LineGeoref.from_dict(lp.project.georef).x2 == 3
    # se mueve la carpeta completa: se encuentra por ruta relativa
    moved = tmp_path / "movido"
    shutil.move(str(tmp_path / "campo"), moved)
    lp2 = load_project(str(moved / "estudio.srproj"))
    assert lp2.source == str(moved / "L001.DZT")
    # el original cambió → advertencia
    with open(moved / "L001.DZT", "ab") as f:
        f.write(b"\0" * 1024)
    assert "cambió" in load_project(str(moved / "estudio.srproj")).warnings[0]


def test_project_embedded_source(tmp_path):
    src, proj = _project_with_source(tmp_path)
    p = tmp_path / "con_datos.srproj"
    save_project(str(p), proj, embed_source=True)
    src.unlink()
    lp = load_project(str(p), cache_dir=str(tmp_path / "cache"))
    assert lp.source.endswith("L001.DZT") and (tmp_path / "cache" / "L001.DZT").exists()


def test_project_missing_and_corrupt(tmp_path):
    src, proj = _project_with_source(tmp_path)
    p = tmp_path / "solo.srproj"
    save_project(str(p), proj)
    src.unlink()
    lp = load_project(str(p))
    assert lp.source is None and "No se encontró" in lp.warnings[0]
    bad = tmp_path / "malo.srproj"
    bad.write_bytes(b"no es zip")
    with pytest.raises(ProjectError):
        load_project(str(bad))


def test_apply_overrides():
    rg = layered()
    out = apply_overrides(rg, {"v_m_ns": 0.08, "spm": 25.0, "antenna_mhz": 270})
    assert out.v_m_ns == 0.08 and out.antenna_mhz == 270 and out.x_m[1] == pytest.approx(0.04)
    assert not apply_overrides(rg, {"spm": 0}).distance_calibrated
    assert math.isclose(apply_overrides(rg, {}).v_m_ns, rg.v_m_ns)


def test_fit_hyperbola_one_branch_never_crashes():
    # Regresión: con puntos de una sola rama la estimación inicial de x0 caía fuera de los límites
    # del optimizador («Initial guess is outside of provided bounds»).
    rng = np.random.default_rng(3)
    for _ in range(20):
        x = np.sort(rng.uniform(3.1, 3.6, 6))
        t = hyperbola_time(x, 3.0, 10.0, 0.1) + rng.normal(0, 0.15, x.size)
        try:
            h = fit_hyperbola(x, t)
            assert 0.01 <= h.v_m_ns <= 0.3
        except HyperbolaFitError:
            pass


def test_kirchhoff_vertical_smear_is_small():
    # Con apertura grande las ramas lejanas se acercan a las del evento y dejan un «rastro» vertical
    # sobre el ápice; el peso cos² lo mantiene bajo (con cos¹ era ≈ 0,11).
    rg = diffraction()
    out = get_step("migration_kirchhoff").apply(rg, {"v_m_ns": 0.1, "aperture_m": 2.5}).data.astype(float)
    e = out**2
    assert e[20:140, 140:161].sum() / e[150:171, 140:161].sum() < 0.05
