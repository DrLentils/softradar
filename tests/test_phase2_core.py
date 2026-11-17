"""Fase 2 (sin Qt): apilamiento, distancia, recorte, plantillas, lote, wiggle y manual."""

import csv
import threading

import numpy as np
import pytest
from PIL import Image

from softradar.core.display import DisplaySettings, wiggle_indices
from softradar.core.model import GpsTrack, Radargram
from softradar.core.synthetic import SyntheticSpec, make_synthetic
from softradar.export.figure import FigureOptions, export_figure
from softradar.help.manual import manual_html, sections, step_anchor
from softradar.io.demo import write_demo_dzt
from softradar.processing.base import all_steps, get_step
from softradar.processing.batch import BatchOptions, run_batch
from softradar.processing.distance import clean_marks, positions_from_marks
from softradar.processing.flow import Flow, FlowRunner, StepConfig
from softradar.processing.templates import (
    BUILTIN_TEMPLATES,
    TemplateError,
    list_user_templates,
    load_flow,
    parse_flow,
    save_flow,
    template_flow,
    user_templates_dir,
)


def _rg_with_gps(n=100, ns=64, calibrated=True, marks=(10, 50, 90)):
    data = np.random.default_rng(0).normal(0, 1, (ns, n)).astype(np.float32)
    x = np.arange(n) * 0.05 if calibrated else np.arange(n, dtype=float)
    gps = GpsTrack(lon=np.linspace(-74, -73.9, n), lat=np.linspace(4.6, 4.7, n), elev_m=np.full(n, 2600.0))
    return Radargram(data=data, dt_ns=0.1, x_m=x, distance_calibrated=calibrated,
                     marks=np.array(marks), gps=gps, antenna_mhz=400)


# --- apilamiento -----------------------------------------------------------------

def test_stack_block_reduces_noise_and_maps_metadata():
    rg = _rg_with_gps(n=102)
    out = get_step("stack").apply(rg, {"mode": "block", "n_traces": 4})
    assert out.n_traces == 26  # 25 bloques completos + 1 de 2 trazas
    assert out.data[:, :25].std() == pytest.approx(rg.data.std() / 2, rel=0.1)  # ruido / √4
    assert out.x_m[0] == pytest.approx(np.mean(rg.x_m[:4]))
    assert list(out.marks) == [2, 12, 22]
    assert len(out.gps.lon) == 26 and out.gps.lat[0] == pytest.approx(rg.gps.lat[:4].mean())


def test_stack_running_keeps_traces():
    rg = _rg_with_gps()
    out = get_step("stack").apply(rg, {"mode": "running", "n_traces": 5})
    assert out.data.shape == rg.data.shape
    assert out.data.std() < rg.data.std() * 0.6


# --- distancia ---------------------------------------------------------------------

def test_clean_marks_drops_double_presses():
    assert list(clean_marks(np.array([0, 1, 100, 200]))) == [0, 100, 200]
    assert list(clean_marks(np.array([5, 6]))) == [5]
    assert list(clean_marks(np.array([5, 60]))) == [5, 60]


def test_distance_by_marks_recovers_true_positions():
    # Caminata con ritmo distinto en cada tramo de 1 m (30 a 70 trazas por metro); marcas en cada
    # metro. La traza i está realmente en true_x[i]; cada traza «sabe» su posición (data = true_x).
    per_m = [30, 55, 70, 40, 62, 35, 50, 45, 68, 33]
    true_x = np.concatenate([k + np.arange(n) / n for k, n in enumerate(per_m)] + [[10.0]])
    marks = np.concatenate([[0], np.cumsum(per_m)])
    data = np.tile(true_x.astype(np.float32), (8, 1))
    rg = Radargram(data=data, dt_ns=0.1, x_m=np.arange(true_x.size, dtype=float), marks=marks)
    out = get_step("distance").apply(rg, {"mode": "marks", "mark_spacing_m": 1.0, "first_mark_m": 0.0,
                                          "dx_m": 0.05})
    assert out.distance_calibrated and out.n_traces == 201
    assert np.allclose(np.diff(out.x_m), 0.05)
    assert np.abs(out.data[0] - out.x_m).max() < 1e-4  # sin normalizar el error llega a ~1,5 m
    assert list(out.marks) == [int(round(k / 0.05)) for k in range(11)]


def test_distance_positions_extrapolate_outside_marks():
    x = positions_from_marks(30, np.array([10, 20]), 2.0, 5.0)
    assert x[10] == 5.0 and x[20] == 7.0
    assert x[0] == pytest.approx(3.0) and x[29] == pytest.approx(8.8)


def test_distance_requires_marks_or_calibration():
    rg = _rg_with_gps(calibrated=False, marks=(5,))
    with pytest.raises(ValueError, match="al menos 2 marcas"):
        get_step("distance").apply(rg, {"mode": "marks"})
    with pytest.raises(ValueError, match="no está calibrada"):
        get_step("distance").apply(rg, {"mode": "uniform"})


def test_distance_uniform_resample_changes_density():
    rg = _rg_with_gps(n=101)  # 0 – 5 m cada 0,05 m
    out = get_step("distance").apply(rg, {"mode": "uniform", "dx_m": 0.1})
    assert out.n_traces == 51 and out.x_m[-1] == pytest.approx(5.0)
    assert list(out.marks) == [5, 25, 45]
    assert out.gps.lon[-1] == pytest.approx(rg.gps.lon[-1])


def test_distance_suggestion_on_real_like_marks():
    rg = _rg_with_gps(n=300, marks=(0, 1, 100, 200))  # 0,05 m/traza, marcas cada 100 → 5 m
    p = get_step("distance").defaults(rg)
    assert p["mode"] == "marks" and p["mark_spacing_m"] == pytest.approx(5.0)
    assert p["dx_m"] == pytest.approx(0.05)


# --- recorte e inversión -----------------------------------------------------------

def test_profile_edit_crop_reverse_origin():
    rg = _rg_with_gps(n=100)  # x 0 – 4,95 m, dt 0,1 ns, 64 muestras
    out = get_step("profile_edit").apply(rg, {
        "x_start_m": 1.0, "x_end_m": 3.0, "t_max_ns": 3.0, "reverse": True,
        "reset_origin": True, "origin_m": 120.0,
    })
    assert out.n_traces == 41 and out.n_samples == 31
    assert out.x_m[0] == pytest.approx(120.0) and out.x_m[-1] == pytest.approx(122.0)
    # la primera traza de salida es la última del recorte (x = 3 m → traza 60)
    assert np.array_equal(out.data[:, 0], rg.data[:31, 60])
    assert list(out.marks) == [10]  # marca original 50 (x = 2,5 m) → 0,5 m desde el final
    assert out.gps.lon[0] == pytest.approx(rg.gps.lon[60])


def test_profile_edit_rejects_empty_crop():
    rg = _rg_with_gps()
    with pytest.raises(ValueError):
        get_step("profile_edit").apply(rg, {"x_start_m": 3.0, "x_end_m": 2.0})


# --- plantillas -------------------------------------------------------------------

@pytest.mark.parametrize("tpl", BUILTIN_TEMPLATES, ids=lambda t: t.name)
def test_builtin_templates_run(tpl):
    rg = make_synthetic(SyntheticSpec(n_traces=200))
    rg = rg.replace(marks=np.array([0, 50, 100, 150]))
    flow = template_flow(tpl, rg)
    assert [s.step_id for s in flow.steps] == [sid for sid, _ in tpl.steps]
    out = FlowRunner().run(rg, flow)
    assert np.isfinite(out.data).all()


def test_template_uses_suggestions_for_antenna():
    tpl = BUILTIN_TEMPLATES[0]
    lo = template_flow(tpl, make_synthetic(SyntheticSpec(f_mhz=100.0)))
    hi = template_flow(tpl, make_synthetic(SyntheticSpec(f_mhz=1600.0)))
    bp = lambda f: next(s for s in f.steps if s.step_id == "bandpass").params  # noqa: E731
    assert bp(lo)["high_mhz"] < bp(hi)["low_mhz"]


def test_flow_file_roundtrip(tmp_path):
    flow = Flow([StepConfig("dewow", {"mode": "wow", "window_ns": 3.25}),
                 StepConfig("stack", {"mode": "running", "n_traces": 7}, enabled=False)])
    p = tmp_path / "mi flujo.srflow"
    save_flow(p, flow, name="Mi flujo", description="Prueba")
    tpl = load_flow(p)
    assert tpl.name == "Mi flujo" and tpl.description == "Prueba"
    out = template_flow(tpl, make_synthetic())
    assert out.steps[0].params["window_ns"] == 3.25
    assert out.steps[1].params["n_traces"] == 7 and out.steps[1].enabled is False


@pytest.mark.parametrize("text,msg", [
    ("{no es json", "JSON"),
    ('{"format": "otra-cosa"}', "softradar-flow"),
    ('{"format": "softradar-flow", "version": 9}', "más reciente"),
    ('{"format": "softradar-flow", "steps": [{"step": "magia"}]}', "desconocido"),
    ('{"format": "softradar-flow", "steps": [{"step": "dewow", "params": {"mode": "xx"}}]}', "Dewow"),
])
def test_bad_flow_files(text, msg):
    with pytest.raises(TemplateError, match=msg):
        parse_flow(text)


def test_user_templates_listing(tmp_path, monkeypatch):
    monkeypatch.setenv("SOFTRADAR_DATA_DIR", str(tmp_path))
    d = user_templates_dir()
    save_flow(f"{d}/a.srflow", Flow([StepConfig("dewow", {})]), name="A")
    (tmp_path / "Plantillas" / "dañada.srflow").write_text("{", encoding="utf-8")
    names = [t.name for t in list_user_templates()]
    assert names == ["A"]


# --- lote ---------------------------------------------------------------------------

def test_batch_processes_good_files_and_logs_failures(tmp_path):
    files = []
    for i in range(2):
        p = tmp_path / f"L00{i}.DZT"
        write_demo_dzt(p, n_traces=120)
        files.append(str(p))
    bad = tmp_path / "MALO.DZT"
    bad.write_bytes(b"\x00" * 100)
    files.insert(1, str(bad))
    flow = template_flow(BUILTIN_TEMPLATES[0], None)
    seen = []
    out_dir = tmp_path / "salida"
    rep = run_batch(files, flow, BatchOptions(str(out_dir), fig_format="png", dpi=72),
                    progress=lambda i, n, name: seen.append((i, n)))
    assert rep.n_ok == 2 and rep.n_failed == 1 and not rep.cancelled
    assert (out_dir / "L000.png").exists() and (out_dir / "L001.png").exists()
    with open(rep.log_path, encoding="utf-8-sig") as f:
        rows = list(csv.reader(f, delimiter=";"))
    assert rows[0][0] == "Archivo" and len(rows) == 4
    assert [r[2] for r in rows[1:]] == ["OK", "FALLÓ", "OK"]
    assert load_flow(rep.flow_path).steps[0][0] == "time_zero"
    assert seen[0] == (0, 3) and seen[-1] == (3, 3)
    # sin sobrescribir: un segundo lote crea nombres nuevos
    rep2 = run_batch(files[:1], flow, BatchOptions(str(out_dir), dpi=72))
    assert rep2.items[0].outputs[0].endswith("L000_1.png")


def test_batch_cancel(tmp_path):
    p = tmp_path / "A.DZT"
    write_demo_dzt(p, n_traces=50)
    ev = threading.Event()
    ev.set()
    rep = run_batch([str(p)], Flow(), BatchOptions(str(tmp_path / "o")), cancel=ev)
    assert rep.cancelled and rep.items == []


# --- wiggle y figuras ---------------------------------------------------------------

def test_wiggle_indices_decimate():
    assert len(wiggle_indices(0, 100, 150)) == 100
    idx = wiggle_indices(0, 1000, 150)
    assert len(idx) <= 150 and idx[1] - idx[0] == 7


@pytest.mark.parametrize("mode", ["wiggle", "both"])
def test_export_wiggle_modes(tmp_path, mode):
    rg = make_synthetic(SyntheticSpec(n_traces=80))
    p = tmp_path / f"w_{mode}.pdf"
    export_figure(rg, str(p), FigureOptions(display=DisplaySettings(view_mode=mode), dpi=100))
    assert p.stat().st_size > 1000


def test_tiff_keeps_resolution(tmp_path):
    rg = make_synthetic(SyntheticSpec(n_traces=40, n_samples=64))
    p = tmp_path / "f.tif"
    export_figure(rg, str(p), FigureOptions(dpi=300, width_cm=8, height_cm=5))
    with Image.open(p) as im:
        assert round(im.info["dpi"][0]) == 300
        assert im.info.get("compression") == "tiff_lzw"


# --- manual ---------------------------------------------------------------------------

def test_manual_documents_every_step():
    secs = sections()
    anchors = [s.anchor for s in secs]
    assert len(anchors) == len(set(anchors))
    for st in all_steps():
        assert step_anchor(st.id) in anchors
    html = manual_html(secs)
    for st in all_steps():
        assert st.name in html
    assert "Deshacer" in html and "Lote" in html
