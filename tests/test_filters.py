"""Pruebas de los filtros de la Fase 1 con datos sintéticos de respuesta conocida."""

import numpy as np
import pytest

from softradar.core.synthetic import SyntheticSpec, make_synthetic, ricker
from softradar.processing.background import background_removal
from softradar.processing.bandpass import amplitude_spectrum, butterworth, fir
from softradar.processing.base import all_steps, get_step
from softradar.processing.dewow import dewow
from softradar.processing.gain import agc, points_curve, power_curve, sec_curve
from softradar.processing.timezero import align_traces


def rms(a):
    return float(np.sqrt(np.mean(np.asarray(a, dtype=np.float64) ** 2)))


# --- tiempo cero ---------------------------------------------------------------

def test_time_zero_auto_break():
    rg = make_synthetic(SyntheticSpec(t_direct_ns=8.0))
    out = get_step("time_zero").apply(rg, {"mode": "auto_break", "threshold_pct": 10})
    # El primer arribo (umbral 10 %) cae ~0,6–0,85 períodos antes del centro de la ondícula
    # (el pasaaltos previo a la detección, de un período, adelanta el arribo ~0,2 períodos).
    assert out.n_samples < rg.n_samples
    assert -rg.dt_ns < out.t0_ns <= 0
    centre = out.t_ns[np.argmax(np.abs(out.data[:, 0]))]
    assert 0.5 < centre < 2.5


def test_time_zero_auto_peak_puts_first_lobe_at_zero():
    # El primer pico de una Ricker es su lóbulo lateral (44,6 % del central), a
    # τ = −√1,5 / (π f) ≈ −0,975 ns del centro para 400 MHz.
    rg = make_synthetic(SyntheticSpec(t_direct_ns=8.0, hyperbolas=[]))
    out = get_step("time_zero").apply(rg, {"mode": "auto_peak", "threshold_pct": 10})
    lobe = np.sqrt(1.5) / (np.pi * 0.4)
    centre = out.t_ns[np.argmax(np.abs(out.data[:, 0]))]
    assert abs(centre - lobe) <= rg.dt_ns


@pytest.mark.parametrize("threshold_pct", [1.0, 5.0, 10.0])
def test_time_zero_strong_wow_not_at_first_sample(threshold_pct):
    # Regresión: con «wow» fuerte el detector se disparaba en la muestra 0.
    spec = SyntheticSpec(
        n_samples=1024, dt_ns=0.0625, t_direct_ns=6.0, direct_amp=6.0, hyperbolas=[],
        layers=[(25.0, 0.8)], atten_db_ns=0.4, wow_amp=10.0, dc=1.5, noise=0.003,
    )
    rg = make_synthetic(spec)
    out = get_step("time_zero").apply(rg, {"mode": "auto_break", "threshold_pct": threshold_pct})
    cut_ns = rg.n_samples * rg.dt_ns - out.n_samples * out.dt_ns
    # El arribo de una Ricker de 400 MHz empieza ~1,5 ns antes de su centro (6 ns).
    assert 3.0 < cut_ns < 6.0


def test_time_zero_manual():
    rg = make_synthetic(SyntheticSpec(t_direct_ns=8.0, dt_ns=0.1))
    out = get_step("time_zero").apply(rg, {"mode": "manual", "t0_ns": 8.0})
    assert out.n_samples == rg.n_samples - 80
    assert out.t_ns[0] == pytest.approx(0.0, abs=1e-9)


def test_align_traces():
    rg = make_synthetic(SyntheticSpec(hyperbolas=[]))
    shifts = np.random.default_rng(1).integers(-10, 10, rg.n_traces)
    jitter = np.stack([np.roll(rg.data[:, i], s) for i, s in enumerate(shifts)], axis=1)
    aligned = align_traces(jitter, 10.0)
    idx = np.argmax(np.abs(aligned), axis=0)
    assert np.ptp(idx) <= 1


# --- dewow ---------------------------------------------------------------------

def test_dewow_removes_dc_and_wow_keeps_wavelet():
    clean = make_synthetic(SyntheticSpec(hyperbolas=[], layers=[(20, 1.0)]))
    dirty = make_synthetic(SyntheticSpec(hyperbolas=[], layers=[(20, 1.0)], wow_amp=8.0, dc=3.0))
    out = dewow(dirty.data, dirty.dt_ns, window_ns=5.0)
    assert abs(float(out.mean())) < 0.05
    c = np.corrcoef(out[:, 0], clean.data[:, 0])[0, 1]
    assert c > 0.95


def test_dc_mode():
    rg = make_synthetic(SyntheticSpec(dc=10.0))
    out = get_step("dewow").apply(rg, {"mode": "dc"})
    assert np.allclose(out.data.mean(axis=0), 0, atol=1e-4)


# --- remoción de fondo ---------------------------------------------------------

@pytest.mark.parametrize("mode", ["global_mean", "global_median", "window"])
def test_background_removes_flat_keeps_hyperbola(mode):
    flat = make_synthetic(SyntheticSpec(hyperbolas=[], layers=[(10, 2.0)]))
    hyp = make_synthetic(SyntheticSpec(hyperbolas=[(4.0, 0.6, 1.0)], direct_amp=0.0))
    both = flat.data + hyp.data
    out = background_removal(both, mode, n_traces=201)
    resid_flat = rms(background_removal(flat.data, mode, n_traces=201))
    assert resid_flat < 0.01 * rms(flat.data)
    assert rms(out) > 0.5 * rms(hyp.data)


def test_background_start_time_preserves_top():
    rg = make_synthetic(SyntheticSpec(hyperbolas=[]))
    out = get_step("background").apply(rg, {"mode": "global_mean", "t_start_ns": 20.0})
    i = int(20.0 / rg.dt_ns)
    assert np.allclose(out.data[: i - 1], rg.data[: i - 1])


# --- pasabanda -----------------------------------------------------------------

def _tones(dt_ns, n, freqs_mhz):
    t = np.arange(n) * dt_ns * 1e-3  # µs
    return np.stack([np.sin(2 * np.pi * f * t) for f in freqs_mhz], axis=1).astype(np.float32)


@pytest.mark.parametrize("kind", ["butter", "fir"])
def test_bandpass_passes_band_rejects_outside(kind):
    dt = 0.1  # fs = 10 GHz
    tones = _tones(dt, 4096, [400.0, 30.0, 3000.0])
    func = butterworth if kind == "butter" else fir
    kw = {"order": 4} if kind == "butter" else {"numtaps": 301}
    out = func(tones, 10000.0, 200.0, 800.0, **kw)
    core = slice(600, -600)
    ratio = [rms(out[core, i]) / rms(tones[core, i]) for i in range(3)]
    assert ratio[0] == pytest.approx(1.0, abs=0.08)
    assert 20 * np.log10(ratio[1]) < -20
    assert 20 * np.log10(ratio[2]) < -20


def test_bandpass_zero_phase():
    rg = make_synthetic(SyntheticSpec(hyperbolas=[]))
    out = butterworth(rg.data, rg.fs_mhz, 100, 1000, 4)
    assert np.argmax(np.abs(out[:, 0])) == np.argmax(np.abs(rg.data[:, 0]))


def test_bandpass_nyquist_error():
    rg = make_synthetic()
    with pytest.raises(ValueError):
        get_step("bandpass").apply(rg, {"low_mhz": 6000, "high_mhz": 0})


def test_spectrum_peak_at_antenna_frequency():
    rg = make_synthetic(SyntheticSpec(f_mhz=400.0, hyperbolas=[], n_samples=1024))
    f, a = amplitude_spectrum(rg.data, rg.dt_ns)
    # el pico de la Ricker está en f_central
    assert f[np.argmax(a)] == pytest.approx(400.0, rel=0.1)


# --- ganancias -----------------------------------------------------------------

def test_sec_curve_values():
    t = np.array([-5.0, 0.0, 20.0, 1000.0])
    g = sec_curve(t, rate=3.0, unit="db_m", v_m_ns=0.1, max_db=40.0)
    assert g[0] == 1.0 and g[1] == 1.0
    assert 20 * np.log10(g[2]) == pytest.approx(3.0)  # 20 ns · 0,1/2 = 1 m → 3 dB
    assert 20 * np.log10(g[3]) == pytest.approx(40.0)  # limitado


def test_power_and_points_curves():
    t = np.linspace(0, 100, 101)
    g = power_curve(t, 2.0, 1.0)
    assert g[50] / g[10] == pytest.approx(25.0)
    gp = points_curve(t, [[0, 0], [50, 20], [100, 20]])
    assert gp[0] == pytest.approx(1.0) and gp[25] == pytest.approx(10 ** 0.5) and gp[100] == pytest.approx(10)


def test_agc_equalizes():
    s = SyntheticSpec(hyperbolas=[], layers=[(10, 1.0), (60, 1.0)], atten_db_ns=0.5, direct_amp=1.0,
                      n_samples=1024)
    rg = make_synthetic(s)
    out = agc(rg.data, rg.dt_ns, 10.0)
    i1 = int((8 + 10) / rg.dt_ns)
    i2 = int((8 + 60) / rg.dt_ns)
    before = abs(rg.data[i1, 0]) / abs(rg.data[i2, 0])
    after = abs(out[i1, 0]) / abs(out[i2, 0])
    assert before > 15  # 50 ns × 0,5 dB/ns = 25 dB
    assert after == pytest.approx(1.0, rel=0.3)


def test_gain_steps_keep_shape_and_type():
    rg = make_synthetic()
    for sid in ["gain_agc", "gain_sec", "gain_linear", "gain_power", "gain_points"]:
        out = get_step(sid).apply(rg, get_step(sid).defaults(rg))
        assert out.data.shape == rg.data.shape and out.data.dtype == np.float32
        assert np.isfinite(out.data).all()


# --- ayuda / metadatos ---------------------------------------------------------

def test_every_step_has_spanish_help():
    for step in all_steps():
        assert len(step.what) > 40 and len(step.when) > 30, step.id
        for p in step.params:
            assert p.tooltip, f"{step.id}.{p.name} sin tooltip"
            assert p.typical, f"{step.id}.{p.name} sin rango típico"
            if p.kind == "float":
                assert p.unit, f"{step.id}.{p.name} sin unidad"
        html = step.help_html()
        assert "Qué hace" in html and "Cuándo usarlo" in html


def test_purity_input_not_modified():
    from softradar.core.model import GpsTrack

    rg = make_synthetic(SyntheticSpec(wow_amp=1.0))
    n = rg.n_traces
    rg = rg.replace(marks=np.array([0, 100, 200, 300]), gps=GpsTrack(
        lon=-74.08 + np.arange(n) * 2e-7, lat=np.full(n, 4.61), elev_m=2600 + np.sin(np.arange(n) / 50)))
    before = rg.data.copy()
    for step in all_steps():
        step.apply(rg, step.defaults(rg))
    assert np.array_equal(rg.data, before)


def test_ricker_peak():
    assert ricker(np.array([0.0]), 400)[0] == 1.0
