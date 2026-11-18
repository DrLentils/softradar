"""Fase 5 en la interfaz: ventana de rejillas 3D, cortes y exportaciones."""

import zipfile

import numpy as np
import pytest

from softradar.core.display import DisplaySettings
from softradar.core.model import GpsTrack
from softradar.core.synthetic import SyntheticSpec, make_synthetic
from softradar.export.crs import from_crs
from softradar.io.dzt_writer import write_dzt
from softradar.io.segy import write_segy
from softradar.processing.flow import Flow
from softradar.ui.grid_window import GridWindow
from softradar.ui.widgets import setup_locale_and_pyqtgraph

E0, N0 = 4_880_000.0, 2_067_000.0


def lines(n=5):
    return [make_synthetic(SyntheticSpec(n_traces=150, n_samples=256, dt_ns=0.1, v_m_ns=0.1, dx_m=0.02,
                                         t_direct_ns=0.0, direct_amp=0.0, hyperbolas=[(0.8 + 0.3 * k, 0.5, 1.0)],
                                         seed=k)) for k in range(n)]


@pytest.fixture
def gw(qtbot, tmp_path):
    setup_locale_and_pyqtgraph()
    w = GridWindow(Flow(), DisplaySettings(), start_dir=str(tmp_path))
    qtbot.addWidget(w)
    w.show()
    return w


def build(gw, qtbot):
    with qtbot.waitSignal(gw.built, timeout=20000):
        assert gw.start_build()


def test_local_grid_slices_and_exports(gw, qtbot, tmp_path):
    paths = []
    for k, rg in enumerate(lines()):
        p = tmp_path / f"L{k:02d}.DZT"
        write_dzt(p, rg.data, range_ns=25.6, spm=50.0)
        paths.append(str(p))
    gw.add_paths(paths[::-1])
    gw.files.clear()
    gw.add_paths(paths)
    gw.sp_spacing.setValue(0.5)
    gw.sp_dx.setValue(0.05)
    gw.sp_dy.setValue(0.25)
    build(gw, qtbot)
    vol = gw.volume
    assert vol is not None and vol.data.shape[1] == 9 and len(vol.names) == 5
    gw.sp_thick.setValue(1.0)
    gw.sl.setValue(int(np.argmin(np.abs(gw.v_axis - 10.0))))  # ápice: 2·0,5/0,1 = 10 ns
    z, xa, ya, label, grid = gw.current_slice()
    assert "10" in label and grid is None
    peaks = xa[np.nanargmax(z[::2], axis=1)]  # filas de las líneas originales (cada 2 por dy = 0,25)
    assert np.allclose(peaks, 0.8 + 0.3 * np.arange(5), atol=0.06)
    # lo dibujado: filas = y (entre líneas), columnas = x; la tubería de la línea 1 en (0,8; 0)
    img = gw.img.image
    assert img.shape == z.shape
    br = gw.img.mapRectToParent(gw.img.boundingRect())
    assert br.left() == pytest.approx(xa[0] - (xa[1] - xa[0]) / 2) and br.top() == pytest.approx(ya[0] - 0.125)
    assert br.width() == pytest.approx(xa.size * (xa[1] - xa[0]))
    assert not gw.btn_kmz.isEnabled()
    png = gw.export_png(str(tmp_path / "c.png"))
    assert png and not (tmp_path / "c.pgw").exists()
    outs = gw.export_all(str(tmp_path / "todos"), step=50)
    assert len(outs) == len(range(0, gw.v_axis.size, 50))
    # con la rejilla ubicada se exporta con coordenadas
    gw.box_geo.setChecked(True)
    gw.sp_e0.setValue(E0)
    gw.sp_n0.setValue(N0)
    gw.sp_az.setValue(90.0)
    build(gw, qtbot)
    assert gw.btn_kmz.isEnabled() and gw.volume.georeferenced
    gw.export_png(str(tmp_path / "g.png"))
    assert float((tmp_path / "g.pgw").read_text().split()[4]) == pytest.approx(E0, abs=0.2)
    kmz = gw.export_kmz(str(tmp_path / "c.kmz"), n_slices=3)
    with zipfile.ZipFile(kmz) as zf:
        assert zf.read("doc.kml").decode().count("<GroundOverlay>") == 3


def test_gps_grid(gw, qtbot, tmp_path):
    paths = []
    for k, rg in enumerate(lines(4)):
        lon, lat = from_crs(E0 + np.asarray(rg.x_m), np.full(rg.n_traces, N0 + 0.5 * k), 9377)
        rg = rg.replace(gps=GpsTrack(lon=lon, lat=lat, elev_m=np.full(rg.n_traces, 2600.0)))
        p = tmp_path / f"G{k}.sgy"
        write_segy(p, rg)
        paths.append(str(p))
    gw.add_paths(paths)
    gw.rb_gps.setChecked(True)
    gw.sp_cell.setValue(0.05)
    gw.sp_maxd.setValue(0.3)
    build(gw, qtbot)
    assert gw.volume is None and len(gw.gps_rgs) == 4 and gw.btn_kmz.isEnabled()
    gw.sl.setValue(int(np.argmin(np.abs(gw.v_axis - 10.0))))
    z, xa, ya, label, grid = gw.current_slice()
    row = int(np.argmin(np.abs((ya + grid.n0) - (N0 + 0.5))))
    assert xa[np.nanargmax(z[row])] + grid.e0 - E0 == pytest.approx(1.1, abs=0.1)
    gw.export_png(str(tmp_path / "gps.png"))
    assert (tmp_path / "gps.pgw").exists()


def test_errors_and_3d_tab(gw, qtbot, tmp_path):
    gw.add_paths([str(tmp_path / "solo.DZT")])
    assert gw.start_build() is False  # necesita al menos 2 perfiles en rejilla local
    rg = lines(2)
    for k in range(2):
        write_dzt(tmp_path / f"S{k}.DZT", rg[k].data, range_ns=25.6, spm=50.0)
    gw.files.clear()
    gw.add_paths([str(tmp_path / "S0.DZT"), str(tmp_path / "S1.DZT")])
    gw.rb_gps.setChecked(True)  # sin GPS → error informado, sin excepción
    with qtbot.waitSignal(gw.bridge.failed, timeout=20000):
        gw.start_build()
    assert "GPS" in gw.status.text()
    gw.rb_local.setChecked(True)
    build(gw, qtbot)
    gw.tabs.setCurrentWidget(gw.tab3d)  # con o sin OpenGL disponible, no debe fallar
    assert gw._gl is not None
