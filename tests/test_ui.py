"""Prueba de integración de la interfaz (sin pantalla: QT_QPA_PLATFORM=offscreen)."""

import pytest

from softradar.export.figure import FigureOptions, export_figure
from softradar.io.demo import write_demo_dzt
from softradar.ui.main_window import MainWindow
from softradar.ui.widgets import LocaleDoubleSpinBox, setup_locale_and_pyqtgraph


@pytest.fixture
def win(qtbot):
    setup_locale_and_pyqtgraph()
    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    return w


def test_open_process_edit_export(win, qtbot, tmp_path):
    p = tmp_path / "DEMO.DZT"
    write_demo_dzt(p, n_traces=600)
    with qtbot.waitSignal(win.ctrl.resultReady, timeout=10000):
        win.open_file(str(p))
    assert win.source is not None and win.source.antenna_mhz == 400
    assert len(win.source.marks) == 2

    with qtbot.waitSignal(win.ctrl.resultReady, timeout=10000):
        win.load_basic_flow()
    assert win.result is not None
    assert win.result.n_samples < win.source.n_samples  # tiempo cero recortó
    assert win.flow_panel.list.count() == 5

    # editar el pasabanda desde el panel de parámetros
    win.flow_panel.list.setCurrentRow(3)
    assert win.param_panel.step.id == "bandpass"
    with qtbot.waitSignal(win.ctrl.resultReady, timeout=10000):
        win.param_panel._set("high_mhz", 600.0)
    assert win.flow_panel.flow.steps[3].params["high_mhz"] == 600.0

    # desactivar un paso
    from PySide6.QtCore import Qt

    with qtbot.waitSignal(win.ctrl.resultReady, timeout=10000):
        win.flow_panel.list.item(2).setCheckState(Qt.CheckState.Unchecked)
    assert not win.flow_panel.flow.steps[2].enabled

    out = tmp_path / "fig.png"
    export_figure(win.result, str(out), FigureOptions(flow_lines=win.flow_panel.flow.describe()))
    assert out.stat().st_size > 10_000


def test_locale_spinbox_accepts_dot_and_comma(qtbot):
    sb = LocaleDoubleSpinBox()
    qtbot.addWidget(sb)
    sb.setDecimals(2)
    sb.setRange(0, 100)
    assert sb.valueFromText("2,5") == 2.5
    assert sb.valueFromText("2.5") == 2.5
    sb.setValue(3.25)
    assert sb.text() == "3,25"
