"""Regresión con archivos reales de campo en data/ (ignorada por git: no se versionan).

Las pruebas se omiten si los archivos no están. Valores de referencia verificados contra
GPRPy (MIT) el 2026-11-17: datos idénticos muestra a muestra (salvo las 2 primeras filas,
que llevan la información de traza/marca y SoftRadar reemplaza).
"""

from pathlib import Path

import numpy as np
import pytest

from softradar.io.dzt import read_dzt
from softradar.processing.timezero import detect_time_zero

DATA = Path(__file__).resolve().parent.parent / "data"
PEL048 = DATA / "PEL_____048.DZT"
REAL_DZT = sorted(DATA.glob("*.DZT")) + sorted(DATA.glob("*.dzt"))


@pytest.mark.skipif(not PEL048.exists(), reason="data/PEL_____048.DZT no disponible")
def test_sir3000_pel048_header():
    (rg,) = read_dzt(PEL048)
    h = rg.header
    assert h["rh_tag"] == 0x0700  # etiqueta no estándar del SIR 3000: solo advierte
    assert any("0x0700" in w for w in h["warnings"])
    assert (h["rh_nsamp"], h["rh_bits"], h["rh_nchan"], h["rh_data"]) == (512, 16, 1, 1024)
    assert h["rhf_range"] == pytest.approx(56.0)
    assert h["rhf_spm"] == pytest.approx(50.0)
    assert h["rhf_sps"] == pytest.approx(100.0)
    assert h["rhf_epsr"] == pytest.approx(8.0)
    assert h["rh_antname"] == "400MHz" and rg.antenna_mhz == 400
    assert h["rh_name"] == "PEL_____048"
    assert rg.data.shape == (512, 164)
    assert rg.dt_ns == pytest.approx(56.0 / 512)
    assert rg.x_m[-1] == pytest.approx(163 / 50.0)
    assert list(rg.marks) == [0, 100]
    assert np.isfinite(rg.data).all() and rg.data.std() > 0


@pytest.mark.skipif(not REAL_DZT, reason="no hay archivos DZT en data/")
@pytest.mark.parametrize("path", REAL_DZT, ids=lambda p: p.name)
def test_all_real_dzt_files_read(path):
    chans = read_dzt(path)
    for rg in chans:
        assert rg.n_traces > 0 and rg.n_samples >= 4
        assert rg.dt_ns > 0 and np.isfinite(rg.data).all()
        # tamaño de archivo coherente con trazas × muestras × bytes por muestra
        h = rg.header
        expected = 1024 * h["rh_nchan"] + rg.n_traces * len(chans) * h["rh_nsamp"] * h["rh_bits"] // 8
        assert h["file_size"] >= expected


@pytest.mark.skipif(not REAL_DZT, reason="no hay archivos DZT en data/")
@pytest.mark.parametrize("path", REAL_DZT, ids=lambda p: p.name)
def test_auto_peak_is_first_strong_lobe(path):
    # Regresión: «primer pico» saltaba entre el 1.er lóbulo fuerte (≈6,5 ns) y el principal (≈7,5 ns).
    # Debe caer siempre 1,3–1,6 ns después del primer arribo (el lóbulo principal, ~2,5–3 ns).
    (rg,) = read_dzt(path)[:1]
    f = rg.antenna_mhz
    t_break = detect_time_zero(rg.data, rg.dt_ns, "auto_break", 10.0, f)
    t_peak = detect_time_zero(rg.data, rg.dt_ns, "auto_peak", 10.0, f)
    assert 0.8 <= t_peak - t_break <= 1.8
