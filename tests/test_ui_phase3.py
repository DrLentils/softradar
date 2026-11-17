"""Fase 3 en la interfaz: picking, hipérbolas, velocidad, georreferenciación, profundidad y proyecto."""

import numpy as np
import pytest

from softradar.analysis.georef import LineGeoref
from softradar.analysis.hyperbola import hyperbola_time
from softradar.analysis.picks import records
from softradar.export.figure import FigureOptions, export_figure
from softradar.io.demo import write_demo_dzt
from softradar.processing.base import get_step
from softradar.processing.flow import Flow, StepConfig
from softradar.ui.main_window import MainWindow
from softradar.ui.widgets import setup_locale_and_pyqtgraph

BOGOTA_CTM12 = (4_880_061.56, 2_067_458.02)


@pytest.fixture
def win(qtbot, tmp_path):
    setup_locale_and_pyqtgraph()
    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    p = tmp_path / "DEMO.DZT"
    write_demo_dzt(p, n_traces=400)  # tuberías a 0,5 m (x = 3 m); onda directa a 6 ns; v = 0,1 m/ns
    with qtbot.waitSignal(w.ctrl.resultReady, timeout=10000):
        w.open_file(str(p))
    return w


def run(win, qtbot, fn):
    with qtbot.waitSignal(win.ctrl.resultReady, timeout=15000):
        fn()


def test_picking_add_remove_undo(win):
    win.set_tool("pick")
    assert win.view.tool_mode == "pick" and win.analysis.currentIndex() == 1
    win.view.sigClicked.emit(3.0, 16.3, 1, 0)  # ápice de la tubería: 6 ns + 2·0,5/0,1
    win.view.sigClicked.emit(5.0, 31.0, 1, 0)
    la = win.analysis.picks.active_layer()
    assert la.name == "Objetos" and len(la.picks) == 2
    assert la.picks[0].t_ns == pytest.approx(16.0, abs=0.3)  # ajustado al pico
    assert win.analysis.tbl_picks.rowCount() == 2
    assert len(win.view._overlay_items) >= 1
    win.view.sigClicked.emit(5.0, 31.0, 2, 0)  # clic derecho: borra el más cercano
    assert len(la.picks) == 1
    win.flow_panel.undo_stack.undo()
    assert len(win.analysis.picks.active_layer().picks) == 2
    assert win.is_dirty() and win.windowTitle().endswith("•")


def test_hyperbola_fit_and_use_velocity(win, qtbot):
    win.set_tool("hyperbola")
    assert win.analysis.rb_points.isChecked()
    for x in np.linspace(2.6, 3.4, 9):
        t = 6.0 + hyperbola_time(np.array([x]), 3.0, 10.0, 0.1)[0]
        win.view.sigClicked.emit(float(x), float(t), 1, 0)
    h = win.analysis.current
    # sin corregir el tiempo cero el ápice queda en 16 ns y la velocidad se sobrestima; con
    # los puntos dados en tiempo absoluto, el ajuste debe ser coherente consigo mismo
    assert h is not None and h.x0_m == pytest.approx(3.0, abs=0.03)
    assert win.analysis.btn_save_hyp.isEnabled()
    win.analysis.save_current()
    assert len(win.analysis.hyps) == 1 and win.analysis.tbl_hyp.rowCount() == 1
    run(win, qtbot, lambda: win.analysis.btn_use_mean.click())
    assert win.source.v_m_ns == pytest.approx(win.analysis.hyps[0].v_m_ns)
    assert win.overrides["v_m_ns"] == pytest.approx(win.analysis.hyps[0].v_m_ns)


def test_hyperbola_after_time_zero_gives_true_velocity(win, qtbot):
    run(win, qtbot, lambda: win.flow_panel.set_flow(
        Flow([StepConfig("time_zero", {"mode": "manual", "t0_ns": 6.0})])))
    win.set_tool("hyperbola")
    for x in np.linspace(2.5, 3.5, 11):
        win.view.sigClicked.emit(float(x), float(hyperbola_time(np.array([x]), 3.0, 10.0, 0.1)[0]), 1, 0)
    h = win.analysis.current
    assert h.v_m_ns == pytest.approx(0.1, rel=0.03) and h.depth_m == pytest.approx(0.5, rel=0.03)


def test_depth_conversion_view_and_pick(win, qtbot):
    rg = win.source
    run(win, qtbot, lambda: win.flow_panel.set_flow(Flow([
        StepConfig("time_zero", {"mode": "manual", "t0_ns": 6.0}),
        StepConfig("depth_conversion", get_step("depth_conversion").defaults(rg)),
    ])))
    assert win.result.is_depth and win.view.plot.getAxis("left").labelText == "Profundidad (m)"
    win.set_tool("pick")
    win.view.sigClicked.emit(3.0, 0.5, 1, 0)
    p = win.analysis.picks.active_layer().picks[0]
    assert p.t_ns is None and p.z_m == pytest.approx(0.5, abs=0.02)
    win.set_tool("hyperbola")
    win.view.sigClicked.emit(3.0, 0.5, 1, 0)
    assert win.analysis.fit_points == []  # no se miden hipérbolas en profundidad


def test_georef_and_records(win, qtbot):
    e0, n0 = BOGOTA_CTM12
    win.georef = LineGeoref("ctm12", e0, n0, e0 + 7.98, n0, elev1_m=2600.0, elev2_m=2600.0)
    run(win, qtbot, win._rebuild_source)
    assert win.source.gps is not None and win.result.gps is not None
    win.set_tool("pick")
    win.view.sigClicked.emit(3.0, 16.3, 1, 0)
    recs = records(win.analysis.picks, win.result)
    assert recs[0].lon is not None and recs[0].cota_m == pytest.approx(2600 - recs[0].z_m)
    from softradar.export.crs import to_crs
    e, _n, _, _ = to_crs([recs[0].lon], [recs[0].lat], "ctm12")
    assert e[0] == pytest.approx(e0 + 3.0, abs=0.05)


def test_project_roundtrip(win, qtbot, tmp_path):
    rg = win.source
    run(win, qtbot, lambda: win.flow_panel.set_flow(Flow([
        StepConfig("time_zero", {"mode": "manual", "t0_ns": 6.0}),
        StepConfig("dewow", get_step("dewow").defaults(rg))])))
    win.set_tool("pick")
    win.view.sigClicked.emit(3.0, 10.0, 1, 0)
    win.analysis.new_layer("horizon", "Nivel freático")
    win.view.sigClicked.emit(1.0, 25.0, 1, 0)
    run(win, qtbot, lambda: win.use_velocity(0.09))
    win.georef = LineGeoref("ctm12", 1000.0, 2000.0, 1000.0, 2007.98)
    win.set_view_mode("both")
    path = str(tmp_path / "estudio.srproj")
    win.project_path = path
    assert win.save_project() and not win.is_dirty() and "•" not in win.windowTitle()

    w2 = MainWindow()
    qtbot.addWidget(w2)
    with qtbot.waitSignal(w2.ctrl.resultReady, timeout=15000):
        assert w2.open_project(path)
    w2.ctrl.wait()
    assert [s.step_id for s in w2.flow_panel.flow.steps] == ["time_zero", "dewow"]
    assert w2.source.v_m_ns == pytest.approx(0.09) and w2.georef.y2 == pytest.approx(2007.98)
    assert [la.name for la in w2.analysis.picks.layers] == ["Objetos", "Nivel freático"]
    assert w2.analysis.picks.n_picks() == 2 and w2.display.view_mode == "both"
    assert not w2.is_dirty() and w2.flow_panel.undo_stack.count() == 0
    assert w2.windowTitle().endswith("estudio.srproj")


def test_figure_with_overlays(win, tmp_path):
    win.set_tool("pick")
    win.view.sigClicked.emit(3.0, 16.3, 1, 0)
    win.analysis.new_layer("horizon", "Capa")
    for x in (1.0, 4.0, 7.0):
        win.view.sigClicked.emit(x, 31.0, 1, 0)
    layers, curves = win.figure_overlays()
    assert [la[0] for la in layers] == ["Objetos", "Capa"]
    p = tmp_path / "f.png"
    export_figure(win.result, str(p), FigureOptions(dpi=80, overlay_layers=layers, overlay_curves=curves))
    assert p.stat().st_size > 5000


def test_horizon_follows_polarity_of_first_pick(win):
    win.set_tool("pick")
    win.analysis.new_layer("horizon", "Capa")
    for x in np.arange(1.0, 7.0, 0.5):
        win.view.sigClicked.emit(float(x), 31.0, 1, 0)
    amps = [p.amplitude for p in win.analysis.picks.active_layer().picks]
    assert len(amps) == 12 and (all(a > 0 for a in amps) or all(a < 0 for a in amps))
