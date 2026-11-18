"""Fase 5 (sin Qt): volumen 3D de perfiles paralelos y cortes en tiempo/profundidad."""

import zipfile

import numpy as np
import pytest

from softradar.analysis.volume import (
    GridLayout,
    build_volume,
    export_slice_png,
    export_slices_kmz,
    gps_slice,
    local_slice_to_en,
    volume_slice,
)
from softradar.core.model import GpsTrack
from softradar.core.synthetic import SyntheticSpec, make_synthetic
from softradar.export.crs import from_crs

E0, N0 = 4_880_000.0, 2_067_000.0  # Bogotá en CTM12 (aprox.)


def pipe_lines(n_lines=6, spacing=0.5, zigzag=False):
    """Tubería en diagonal a 0,6 m: la línea k la cruza en x = 1 + 0,4·k."""
    rgs = []
    for k in range(n_lines):
        rg = make_synthetic(SyntheticSpec(n_traces=200, n_samples=300, dt_ns=0.1, v_m_ns=0.1, dx_m=0.02,
                                          t_direct_ns=0.0, direct_amp=0.0, hyperbolas=[(1.0 + 0.4 * k, 0.6, 1.0)],
                                          seed=k))
        if zigzag and k % 2 == 1:  # recorrida en sentido contrario
            rg = rg.replace(data=np.ascontiguousarray(rg.data[:, ::-1]))
        rgs.append(rg)
    return rgs


def test_volume_shape_and_pipe_in_slice():
    vol = build_volume(pipe_lines(), GridLayout(line_spacing_m=0.5), dx_m=0.05)
    assert vol.data.shape == (300, 6, 80) and np.allclose(vol.line_y_m, np.arange(6) * 0.5)
    z = volume_slice(vol, center=12.0, thickness=1.0, attr="abs_mean")  # ápice: 2·0,6/0,1 = 12 ns
    xmax = vol.x_m[np.argmax(z, axis=1)]
    assert np.allclose(xmax, 1.0 + 0.4 * np.arange(6), atol=0.06)


def test_zigzag_reverses_odd_lines():
    a = build_volume(pipe_lines(), GridLayout(line_spacing_m=0.5), dx_m=0.05)
    b = build_volume(pipe_lines(zigzag=True), GridLayout(line_spacing_m=0.5, zigzag=True), dx_m=0.05)
    assert np.allclose(a.data, b.data, atol=1e-5)


def test_interpolation_between_lines_and_attributes():
    vol = build_volume(pipe_lines(), GridLayout(line_spacing_m=0.5), dx_m=0.05, dy_m=0.1)
    assert vol.y_m.size == 26
    for attr in ("abs_mean", "rms", "envelope"):
        z = volume_slice(vol, 12.0, 1.0, attr)
        assert z.shape == (26, 80) and np.nanmax(z) > 0
    # a mitad de camino entre líneas 0 y 1 la tubería está en x ≈ 1,2 (interpolación lineal de cortes)
    z = volume_slice(vol, 12.0, 1.0)
    assert z[2, np.argmin(np.abs(vol.x_m - 1.0))] > 0.2 * z[0, np.argmin(np.abs(vol.x_m - 1.0))]


def test_offsets_and_errors():
    rgs = pipe_lines(3)
    vol = build_volume(rgs, GridLayout(line_spacing_m=1.0, x_offsets_m=[0.0, 0.5, 1.0]), dx_m=0.1)
    assert vol.x_m[-1] == pytest.approx(rgs[0].x_m[-1] + 1.0, abs=0.1)
    assert np.isnan(vol.data[0, 2, 0]) and not np.isnan(vol.data[0, 0, 0])  # la línea 3 empieza en x = 1
    with pytest.raises(ValueError, match="al menos 2"):
        build_volume(rgs[:1], GridLayout(), 0.1)
    with pytest.raises(ValueError, match="calibrada"):
        build_volume([rgs[0], rgs[1].replace(distance_calibrated=False)], GridLayout(), 0.1)
    with pytest.raises(ValueError, match="intervalo vertical"):
        build_volume([rgs[0], rgs[1].replace(t0_ns=100.0)], GridLayout(), 0.1)


def test_georeferenced_local_grid_to_ctm12(tmp_path):
    vol = build_volume(pipe_lines(), GridLayout(line_spacing_m=0.5), dx_m=0.05)
    vol.origin_e, vol.origin_n, vol.azimuth_deg = E0, N0, 90.0  # x hacia el este, y hacia el norte
    e, n = vol.to_en(np.array([2.0]), np.array([1.0]))
    assert e[0] == pytest.approx(E0 + 2.0) and n[0] == pytest.approx(N0 + 1.0)
    z = volume_slice(vol, 12.0, 1.0)
    Z, grid = local_slice_to_en(vol, z, cell_m=0.05)
    ee, nn = grid.axes()
    # la tubería en la línea 0 (y = 0) está en x = 1 → E0 + 1
    row = np.argmin(np.abs(nn - N0))
    assert ee[np.nanargmax(Z[row])] == pytest.approx(E0 + 1.0, abs=0.1)
    p = tmp_path / "corte.png"
    export_slice_png(str(p), Z, ee, nn, georef=(grid.e0, grid.n0, grid.cell_m))
    pgw = (tmp_path / "corte.pgw").read_text().split()
    assert float(pgw[0]) == pytest.approx(0.05) and float(pgw[3]) == pytest.approx(-0.05)
    assert float(pgw[4]) == pytest.approx(grid.e0 + 0.025)
    from PIL import Image
    with Image.open(p) as im:
        assert im.size == (Z.shape[1], Z.shape[0]) and im.mode == "RGBA"


def test_gps_slice_and_kmz(tmp_path):
    rgs = []
    for k, rg in enumerate(pipe_lines(4, spacing=1.0)):
        e = E0 + np.asarray(rg.x_m)
        n = np.full(rg.n_traces, N0 + 1.0 * k)
        lon, lat = from_crs(e, n, 9377)
        rgs.append(rg.replace(gps=GpsTrack(lon=lon, lat=lat, elev_m=np.full(rg.n_traces, 2600.0))))
    Z, grid = gps_slice(rgs, 12.0, 1.0, "abs_mean", cell_m=0.1, max_dist_m=0.6)
    ee, nn = grid.axes()
    for k in range(4):
        row = np.argmin(np.abs(nn - (N0 + k)))
        assert ee[np.nanargmax(Z[row])] - E0 == pytest.approx(1.0 + 0.4 * k, abs=0.15)
    # entre líneas (a 0,5 m de ambas) hay dato con 0,6 m de alcance, y no lo hay con 0,4 m
    mid = np.argmin(np.abs(nn - (N0 + 1.5)))
    assert np.isfinite(Z[mid]).sum() > 30
    Z4, _ = gps_slice(rgs, 12.0, 1.0, "abs_mean", cell_m=0.1, max_dist_m=0.4)
    assert np.all(np.isnan(Z4[mid]))
    kmz = tmp_path / "cortes.kmz"
    export_slices_kmz(str(kmz), [("12 ns", Z), ("15 ns", Z)], grid)
    with zipfile.ZipFile(kmz) as zf:
        names = zf.namelist()
        kml = zf.read("doc.kml").decode()
    assert "cortes/corte_000.png" in names and kml.count("<GroundOverlay>") == 2
    assert "<west>-74." in kml
    with pytest.raises(ValueError, match="GPS"):
        gps_slice([rgs[0].replace(gps=None)], 12, 1, "rms", 0.1, 1)
