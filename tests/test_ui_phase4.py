"""Fase 4 en la interfaz: abrir DT1, MALÅ, SEG-Y y ASCII; corregir Δt; exportar datos; mapa."""

import numpy as np
import pytest
from PySide6.QtWidgets import QDialog, QFileDialog

from softradar.core.model import GpsTrack
from softradar.core.synthetic import SyntheticSpec, make_synthetic
from softradar.io.ascii import write_ascii
from softradar.io.dt1 import write_dt1
from softradar.io.mala import write_mala
from softradar.io.segy import read_segy, write_segy
from softradar.ui.dialogs import AsciiImportDialog, HeaderDialog
from softradar.ui.main_window import MainWindow
from softradar.ui.map_dialog import TrackMapDialog
from softradar.ui.widgets import setup_locale_and_pyqtgraph


@pytest.fixture
def win(qtbot):
    setup_locale_and_pyqtgraph()
    w = MainWindow()
    qtbot.addWidget(w)
    w.show()
    return w


@pytest.fixture
def rg():
    return make_synthetic(SyntheticSpec(n_traces=80, n_samples=256, dt_ns=0.1))


def open_wait(win, qtbot, path):
    with qtbot.waitSignal(win.ctrl.resultReady, timeout=10000):
        assert win.open_file(str(path))


def test_open_dt1_mala_segy(win, qtbot, tmp_path, rg):
    write_dt1(tmp_path / "L1.DT1", rg.data, 25.5, 0.05, freq_mhz=250)
    write_mala(tmp_path / "M1.rd3", rg.data, 0.1, 0.02)
    write_segy(tmp_path / "S1.sgy", rg)
    open_wait(win, qtbot, tmp_path / "L1.HD")  # el encabezado abre el .DT1
    assert win.source.n_traces == 80 and win.source.antenna_mhz == 250 and win.windowTitle().endswith("L1.DT1")
    open_wait(win, qtbot, tmp_path / "M1.rd3")
    assert win.source.x_m[1] == pytest.approx(0.02)
    open_wait(win, qtbot, tmp_path / "S1.sgy")
    dlg = HeaderDialog(win.source, win)
    assert dlg.dt.value() == pytest.approx(0.1)


def test_header_dt_override(win, qtbot, tmp_path, rg, monkeypatch):
    write_segy(tmp_path / "S2.sgy", rg)
    open_wait(win, qtbot, tmp_path / "S2.sgy")
    orig_values = HeaderDialog.values

    def values(self):
        v = orig_values(self)
        v["dt_ns"] = 0.2  # el archivo traía Δt en otra unidad
        return v

    monkeypatch.setattr(HeaderDialog, "exec", lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(HeaderDialog, "values", values)
    with qtbot.waitSignal(win.ctrl.resultReady, timeout=10000):
        win.show_header()
    assert win.source.dt_ns == pytest.approx(0.2) and win.overrides["dt_ns"] == 0.2
    assert win.is_dirty()


def test_open_ascii_with_dialog_and_project(win, qtbot, tmp_path, rg, monkeypatch):
    p = tmp_path / "matriz.txt"
    np.savetxt(p, rg.data, delimiter=";")  # sin metadatos
    seen = {}

    def fake_exec(self):
        seen["shown"] = True
        self.dt.setValue(0.25)
        self.dx.setValue(0.05)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(AsciiImportDialog, "exec", fake_exec)
    open_wait(win, qtbot, p)
    assert seen and win.source.dt_ns == pytest.approx(0.25) and win.source.x_m[1] == pytest.approx(0.05)
    assert win.overrides["ascii"]["dt_ns"] == 0.25
    proj = tmp_path / "a.srproj"
    win.project_path = str(proj)
    assert win.save_project()
    seen.clear()
    w2 = MainWindow()
    qtbot.addWidget(w2)
    with qtbot.waitSignal(w2.ctrl.resultReady, timeout=10000):
        assert w2.open_project(str(proj))
    assert not seen  # al reabrir el proyecto no se vuelve a preguntar
    assert w2.source.dt_ns == pytest.approx(0.25)


def test_ascii_dialog_reads_metadata(tmp_path, rg, qtbot):
    p = tmp_path / "con_meta.txt"
    write_ascii(p, rg.replace(antenna_mhz=900))
    dlg = AsciiImportDialog(str(p))
    qtbot.addWidget(dlg)
    o = dlg.options()
    assert o["dt_ns"] == pytest.approx(0.1) and o["dx_m"] == pytest.approx(0.02) and o["antenna_mhz"] == 900


def test_export_processed_segy(win, qtbot, tmp_path, rg, monkeypatch):
    write_dt1(tmp_path / "L2.DT1", rg.data, 25.5, 0.05)
    open_wait(win, qtbot, tmp_path / "L2.DT1")
    with qtbot.waitSignal(win.ctrl.resultReady, timeout=10000):
        win.load_basic_flow()
    out = tmp_path / "proc.sgy"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out), "")))
    win.export_data_dialog("segy")
    (back,) = read_segy(out)
    assert back.data.shape == win.result.data.shape
    assert np.corrcoef(back.data.ravel(), win.result.data.ravel())[0, 1] > 0.9999


def test_track_map(win, qtbot, tmp_path, rg):
    n = rg.n_traces
    rg = rg.replace(gps=GpsTrack(lon=-74.08 + np.arange(n) * 2e-7, lat=np.full(n, 4.61), elev_m=np.full(n, 2600.0)))
    p = tmp_path / "g.sgy"
    write_segy(p, rg)
    open_wait(win, qtbot, p)
    assert win.act_map.isEnabled() and win.source.gps is not None
    dlg = TrackMapDialog(win.result, win.analysis.picks)
    qtbot.addWidget(dlg)
    assert len(dlg.plot.getPlotItem().listDataItems()) >= 3  # perfil, inicio y fin
