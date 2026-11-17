"""Fase 4 (sin Qt): lectores DT1/HD, RD3/RD7/RAD, SEG-Y y ASCII; F-K, deconvolución, Hilbert,
corrección topográfica y distancia por GPS."""

import numpy as np
import pytest

from softradar.analysis.picks import PickSet, make_pick, records
from softradar.core.model import GpsTrack, Radargram
from softradar.core.synthetic import SyntheticSpec, make_synthetic, ricker
from softradar.io.ascii import AsciiError, AsciiOptions, read_ascii, write_ascii
from softradar.io.dt1 import Dt1Error, read_dt1, write_dt1
from softradar.io.gps import parse_mala_cor, parse_pulseekko_gps
from softradar.io.mala import MalaError, antenna_mhz_from_text, read_mala, write_mala
from softradar.io.registry import file_filter, read_any, resolve_data_path
from softradar.io.segy import SegyError, float_to_ibm, ibm_to_float, read_segy, write_segy
from softradar.processing.base import get_step
from softradar.processing.decon import deconvolve
from softradar.processing.hilbert import attributes

BOGOTA = (-74.0817, 4.6097)


def synth(n=60, ns=256, dt=0.1):
    return make_synthetic(SyntheticSpec(n_traces=n, n_samples=ns, dt_ns=dt, hyperbolas=[(1.0, 0.4, 1.0)]))


def corr(a, b):
    return np.corrcoef(np.ravel(a), np.ravel(b))[0, 1]


# --- DT1 / HD -----------------------------------------------------------------------------------

def test_dt1_roundtrip_with_gps(tmp_path):
    rg = synth()
    p = tmp_path / "LINE01.DT1"
    write_dt1(p, rg.data, window_ns=25.5, step_m=0.05, freq_mhz=250, tz_point=20, comments=[10, 40])
    (tmp_path / "LINE01.GPS").write_text(
        "Trace #1 at position 0.000\n$GPGGA,120000.00,0436.5820,N,07404.9020,W,1,08,0.9,2600.0,M,0.0,M,,*47\n"
        "Trace #60 at position 2.950\n$GPGGA,120005.00,0436.5830,N,07404.9000,W,1,08,0.9,2601.0,M,0.0,M,,*47\n")
    (out,) = read_dt1(p)
    assert out.data.shape == rg.data.shape and corr(out.data, rg.data) > 0.9999
    assert out.dt_ns == pytest.approx(25.5 / 255) and out.t0_ns == pytest.approx(-20 * out.dt_ns)
    assert out.x_m[1] == pytest.approx(0.05) and out.distance_calibrated and out.antenna_mhz == 250
    assert list(out.marks) == [10, 40]
    assert out.gps is not None and out.gps.lat[0] == pytest.approx(4 + 36.582 / 60)
    assert out.gps.elev_m[-1] == pytest.approx(2601.0)
    assert dict(out.header["summary"])["Formato"].startswith("Sensors")
    assert read_any(str(tmp_path / "LINE01.HD"))[0].n_traces == 60  # elegir el .HD abre el .DT1


def test_dt1_feet_and_missing_header(tmp_path):
    rg = synth(n=10)
    p = tmp_path / "A.DT1"
    write_dt1(p, rg.data, 25.5, 1.0)
    hd = tmp_path / "A.HD"
    hd.write_text(hd.read_text().replace("POSITION UNITS     = m", "POSITION UNITS     = ft"))
    assert read_dt1(p)[0].x_m[1] == pytest.approx(0.3048)
    hd.unlink()
    with pytest.raises(Dt1Error, match=".HD"):
        read_dt1(p)


def test_pulseekko_gps_parser(tmp_path):
    f = tmp_path / "x.GPS"
    f.write_text("Trace #5 at position 1.0\n$GNGGA,1,0436.5820,N,07404.9020,W,4,08,0.9,10.5,M,,,,*00\n"
                 "Trace #6 at position 1.1\n$GPGGA,1,,,,,0,00,,,M,,,,*00\n")
    pts = parse_pulseekko_gps(f)
    assert pts.shape == (1, 4) and pts[0, 0] == 4 and pts[0, 3] == 10.5


# --- MALÅ ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ext,bits32", [(".rd3", False), (".rd7", True)])
def test_mala_roundtrip(tmp_path, ext, bits32):
    rg = synth()
    p = tmp_path / f"DAT_0001{ext}"
    write_mala(p, rg.data, dt_ns=0.1, dx_m=0.02, antenna="800 MHz shielded", bits32=bits32)
    (tmp_path / "DAT_0001.cor").write_text(
        "1\t2026-11-17\t10:00:00\t4.6097\tN\t74.0817\tW\t2600.0\tM\t1\n"
        "60\t2026-11-17\t10:00:30\t4.6098\tN\t74.0816\tW\t2600.5\tM\t1\n")
    (out,) = read_mala(p)
    assert out.data.shape == rg.data.shape and corr(out.data, rg.data) > 0.9999
    assert out.dt_ns == pytest.approx(0.1) and out.x_m[-1] == pytest.approx(59 * 0.02) and out.antenna_mhz == 800
    assert out.gps.lon[0] == pytest.approx(BOGOTA[0]) and out.gps.elev_m[-1] == pytest.approx(2600.5)


def test_mala_errors_and_warnings(tmp_path):
    rg = synth(n=20)
    p = tmp_path / "B.rd3"
    write_mala(p, rg.data, 0.1, 0.05)
    rad = tmp_path / "B.rad"
    rad.write_text(rad.read_text(encoding="latin-1").replace("LAST TRACE:20", "LAST TRACE:25"), encoding="latin-1")
    assert any("25" in w for w in read_mala(p)[0].header["warnings"])
    rad.unlink()
    with pytest.raises(MalaError, match=".RAD"):
        read_mala(p)


@pytest.mark.parametrize("text,f", [("500 MHz shielded", 500), ("1.6 GHz", 1600), ("250", 250), ("", None)])
def test_mala_antenna_text(text, f):
    assert antenna_mhz_from_text(text) == f


def test_mala_cor_parser(tmp_path):
    f = tmp_path / "c.cor"
    f.write_text("3 2026-11-17 10:00:00 4,5 S 74,25 W 12,5 M 2\nbasura\n")
    pts = parse_mala_cor(f)
    assert pts.tolist() == [[2.0, -74.25, -4.5, 12.5]]


# --- SEG-Y -----------------------------------------------------------------------------------------

def test_ibm_float_known_values():
    u = np.array([0x42640000, 0xC276A000, 0x00000000, 0x41100000], dtype=np.uint32)
    assert ibm_to_float(u).tolist() == [100.0, -118.625, 0.0, 1.0]
    x = np.array([1.0, -118.625, 3.14159, 1e-5, 6.02e23])
    assert np.allclose(ibm_to_float(float_to_ibm(x)), x, rtol=1e-6)


@pytest.mark.parametrize("fmt", [1, 2, 3, 5])
@pytest.mark.parametrize("little", [False, True])
def test_segy_roundtrip(tmp_path, fmt, little):
    rg = synth()
    p = tmp_path / "s.sgy"
    write_segy(p, rg, sample_format=fmt, little_endian=little)
    (out,) = read_segy(p)
    assert out.data.shape == rg.data.shape and corr(out.data, rg.data) > 0.9999
    assert out.dt_ns == pytest.approx(0.1) and out.header["dt_unit"] == "ps"
    assert out.distance_calibrated and out.x_m[-1] == pytest.approx(rg.x_m[-1], abs=1e-3)
    assert any("picosegundos" in w for w in out.header["warnings"])


def test_segy_gps_arcseconds_and_dt_unit(tmp_path):
    rg = synth()
    n = rg.n_traces
    rg = rg.replace(gps=GpsTrack(lon=BOGOTA[0] + np.arange(n) * 1e-6, lat=np.full(n, BOGOTA[1]),
                                 elev_m=np.full(n, 2600.25)))
    p = tmp_path / "g.segy"
    write_segy(p, rg)
    (out,) = read_segy(p)
    assert out.gps.lon[5] == pytest.approx(rg.gps.lon[5], abs=1e-7) and out.gps.elev_m[0] == pytest.approx(2600.25)
    assert out.x_m[-1] == pytest.approx((n - 1) * 1e-6 * 111_000, rel=0.02)  # ~0,11 m por 1e-6°
    assert read_segy(p, dt_unit="ns")[0].dt_ns == pytest.approx(100.0)


def test_segy_ebcdic_header_and_errors(tmp_path):
    rg = synth(n=5)
    p = tmp_path / "e.sgy"
    write_segy(p, rg)
    raw = bytearray(p.read_bytes())
    raw[:3200] = "C 1 CLIENTE GPR PRUEBA".ljust(3200).encode("cp500")
    p.write_bytes(bytes(raw))
    assert read_segy(p)[0].header["text"].startswith("C 1 CLIENTE GPR PRUEBA")
    raw[3224:3226] = b"\x00\x09"  # formato inexistente
    p.write_bytes(bytes(raw))
    with pytest.raises(SegyError, match="formato"):
        read_segy(p)
    (tmp_path / "corto.sgy").write_bytes(b"\0" * 100)
    with pytest.raises(SegyError):
        read_segy(tmp_path / "corto.sgy")


# --- ASCII -------------------------------------------------------------------------------------------

def test_ascii_roundtrip_excel_and_standard(tmp_path):
    rg = synth().replace(t0_ns=-1.5, antenna_mhz=400)
    for excel in (True, False):
        p = tmp_path / f"m_{excel}.txt"
        write_ascii(p, rg, excel_es=excel)
        (out,) = read_ascii(p)
        assert out.data.shape == rg.data.shape and np.allclose(out.data, rg.data, atol=1e-5 * np.abs(rg.data).max())
        assert out.dt_ns == pytest.approx(0.1) and out.t0_ns == pytest.approx(-1.5) and out.antenna_mhz == 400
        assert out.x_m[1] == pytest.approx(0.02) and out.distance_calibrated


def test_ascii_transposed_and_options(tmp_path):
    rg = synth(n=8)
    p = tmp_path / "t.dat"
    np.savetxt(p, rg.data.T, delimiter="\t", header="Matriz sin metadatos")
    (auto,) = read_ascii(p)  # sin indicaciones asume filas = muestras
    assert auto.data.shape == (8, rg.n_samples) and auto.header["warnings"]
    (out,) = read_ascii(p, AsciiOptions(layout="traces_in_rows", dt_ns=0.2, dx_m=0.1))
    assert out.data.shape == rg.data.shape and out.dt_ns == 0.2 and out.x_m[-1] == pytest.approx(0.7)


def test_ascii_xyz(tmp_path):
    xs, ts = np.arange(6) * 0.5, np.arange(10) * 0.25
    X, T = np.meshgrid(xs, ts, indexing="ij")
    A = np.sin(X + T)
    p = tmp_path / "xyz.csv"
    np.savetxt(p, np.column_stack([X.ravel(), T.ravel(), A.ravel()]), delimiter=",", fmt="%.6f",
               header="x,t,amp", comments="")
    (out,) = read_ascii(p, AsciiOptions(layout="xyz"))
    assert out.data.shape == (10, 6) and out.dt_ns == pytest.approx(0.25)
    assert out.data[3, 2] == pytest.approx(np.sin(1.0 + 0.75), abs=1e-5)
    np.savetxt(p, np.column_stack([X.ravel()[:-1], T.ravel()[:-1], A.ravel()[:-1]]), delimiter=",")
    with pytest.raises(AsciiError, match="rejilla"):
        read_ascii(p, AsciiOptions(layout="xyz"))


def test_registry_lists_formats(tmp_path):
    f = file_filter()
    for ext in ("*.dzt", "*.dt1", "*.rd3", "*.rd7", "*.sgy", "*.segy", "*.txt", "*.hd", "*.rad"):
        assert ext in f
    p = tmp_path / "Q.rd3"
    write_mala(p, synth(n=4).data, 0.1, 0.1)
    assert resolve_data_path(str(tmp_path / "Q.rad")) == str(p)


# --- F-K -----------------------------------------------------------------------------------------------

def _fk_test_data():
    ns, nx, dt, dx = 400, 200, 0.1, 0.02
    t = np.arange(ns) * dt
    data = np.zeros((ns, nx))
    data += ricker(t[:, None] - 10.0, 400)                            # capa plana a 10 ns
    data += ricker(t[:, None] - (5 + 0.3 * np.arange(nx) * 1)[None, :] / 1, 400)  # evento muy inclinado
    return Radargram(data=data.astype(np.float32), dt_ns=dt, x_m=np.arange(nx) * dx, distance_calibrated=True)


def test_fk_removes_steep_dips_keeps_flat():
    rg = _fk_test_data()
    flat = ricker(rg.t_ns[:, None] - 10.0, 400) * np.ones((1, rg.n_traces))
    out = get_step("fk_filter").apply(rg, {"mode": "dip", "v_m_ns": 0.15, "taper_pct": 20})
    inner = slice(30, 170)
    resid = out.data[:, inner] - flat[:, inner]
    assert np.sum(resid**2) < 0.1 * np.sum((rg.data[:, inner] - flat[:, inner]) ** 2)
    assert corr(out.data[60:140, inner], flat[60:140, inner]) > 0.9


def test_fk_horizontal_removes_banding_and_requirements():
    rg = _fk_test_data()
    out = get_step("fk_filter").apply(rg, {"mode": "horizontal", "wavelength_m": 1.0, "taper_pct": 20})
    assert np.abs(out.data[100, 50:150]).max() < 0.15  # la capa plana (10 ns) desaparece
    with pytest.raises(ValueError, match="calibrada"):
        get_step("fk_filter").apply(rg.replace(distance_calibrated=False), {})


# --- deconvolución -----------------------------------------------------------------------------------

def _reverb(n=120):
    t = np.arange(600) * 0.1
    w = ricker(t - 10, 400)
    trace = w - 0.6 * ricker(t - 16, 400) + 0.36 * ricker(t - 22, 400) - 0.216 * ricker(t - 28, 400)
    return t, np.tile(trace[:, None], (1, n)).astype(np.float32), w


def test_predictive_decon_removes_reverberation():
    t, data, w = _reverb()
    out = deconvolve(data, 0.1, 0.0, op_ns=20, gap_ns=3.0, prewhite_pct=0.1, win=(0, 60), single=True)
    tail = (t > 14) & (t < 32)
    assert np.sum(out[tail, 0] ** 2) < 0.2 * np.sum(data[tail, 0] ** 2)
    head = (t > 7) & (t < 13)
    assert corr(out[head, 0], w[head]) > 0.95


def test_spike_decon_compresses_wavelet():
    rng = np.random.default_rng(0)
    refl = np.zeros(400)
    refl[rng.choice(np.arange(50, 350), 12, replace=False)] = rng.normal(0, 1, 12)
    wave = ricker(np.arange(-40, 41) * 0.1, 400)
    tr = np.convolve(refl, wave, mode="same")
    data = np.tile(tr[:, None], (1, 20)).astype(np.float32)
    rg = Radargram(data=data, dt_ns=0.1, x_m=np.arange(20) * 0.02, antenna_mhz=400)
    def lobe(x):  # primer cruce por cero de la autocorrelación = duración efectiva de la ondícula
        r = np.correlate(x, x, "full")[x.size - 1:]
        return int(np.argmax(r / r[0] < 0))

    def run(pw):
        out = get_step("deconvolution").apply(rg, {"kind": "spike", "op_ns": 4.0, "prewhite_pct": pw,
                                                   "operator": "single", "win_start_ns": 0, "win_end_ns": 0})
        return lobe(out.data[:, 0].astype(float))

    # Señal de banda limitada (≤ 1 GHz con Nyquist de 5 GHz): la compresión posible es moderada.
    assert run(1.0) < lobe(tr)
    assert run(1.0) <= run(5.0)  # más preblanqueo = efecto más suave


# --- Hilbert -----------------------------------------------------------------------------------------

def test_hilbert_attributes():
    t = np.arange(1000) * 0.1
    env = np.exp(-((t - 50) / 15) ** 2)
    sig = (env * np.cos(2 * np.pi * 0.4 * t))[:, None].astype(np.float32)
    e = attributes(sig, 0.1, "envelope")[:, 0]
    assert np.allclose(e[200:800], env[200:800], atol=0.02)
    f = attributes(sig, 0.1, "frequency")[:, 0]
    assert np.median(f[350:650]) == pytest.approx(400, rel=0.02)
    assert np.abs(attributes(sig, 0.1, "cos_phase")).max() <= 1.0 + 1e-6
    ph = attributes(sig, 0.1, "phase")
    assert ph.min() >= -180.0001 and ph.max() <= 180.0001


# --- corrección topográfica --------------------------------------------------------------------------

def _topo_rg(depth=False):
    n, ns, dt = 50, 400, 0.1
    t = np.arange(ns) * dt
    data = np.tile(ricker(t - 10.0, 400)[:, None], (1, n)).astype(np.float32)  # capa paralela a la superficie
    elev = 100.0 - 0.02 * np.arange(n)                                          # terreno bajando 1 m en 50 trazas
    gps = GpsTrack(lon=np.full(n, BOGOTA[0]), lat=np.full(n, BOGOTA[1]), elev_m=elev)
    rg = Radargram(data=data, dt_ns=dt, x_m=np.arange(n) * 0.02, distance_calibrated=True, gps=gps, v_m_ns=0.1)
    if depth:
        rg = get_step("depth_conversion").apply(rg, {"mode": "constant", "v_m_ns": 0.1, "dz_m": 0.005, "z_max_m": 0})
    return rg, elev


def test_topo_correction_time():
    rg, elev = _topo_rg()
    out = get_step("topo_correction").apply(rg, {"source": "gps", "datum": "max", "v_m_ns": 0.1})
    assert out.datum_m == pytest.approx(100.0) and out.has_datum
    peaks = out.t_ns[np.argmax(out.data, axis=0)]
    assert np.allclose(peaks, 10.0 + 2 * (100.0 - elev) / 0.1, atol=0.11)
    assert "cota" in out.y_label


def test_topo_correction_depth_table_and_fixed_datum():
    rg, elev = _topo_rg(depth=True)
    p = {"source": "table", "table": [[0.0, 100.0], [0.98, 99.02]], "datum": "value", "datum_m": 101.0}
    out = get_step("topo_correction").apply(rg, p)
    peaks = out.z_m[np.argmax(out.data, axis=0)]
    assert np.allclose(peaks, 0.5 + (101.0 - elev), atol=0.006)
    assert out.y_label.startswith("Profundidad bajo la cota 101,00")
    # picks: la cota = referencia − profundidad
    ps = PickSet()
    ps.add_layer("Capa")
    ps.active_layer().picks.append(make_pick(out, 0.5, 1.5 + 0.5))
    rec = records(ps, out)[0]
    assert rec.cota_m == pytest.approx(101.0 - rec.z_m)


def test_topo_requires_elevations():
    rg, _ = _topo_rg()
    with pytest.raises(ValueError, match="elevaciones"):
        get_step("topo_correction").apply(rg.replace(gps=None), {"source": "gps"})


def test_topo_uses_dt1_topography(tmp_path):
    rg = synth(n=10)
    p = tmp_path / "T.DT1"
    write_dt1(p, rg.data, 25.5, 0.1, topo=np.linspace(50, 49, 10))
    (out,) = read_dt1(p)
    res = get_step("topo_correction").apply(out, {"source": "gps", "datum": "max", "v_m_ns": 0.1})
    assert res.datum_m == pytest.approx(50.0) and res.n_samples > out.n_samples


# --- distancia por GPS -------------------------------------------------------------------------------

def test_distance_from_gps_drops_stationary_traces():
    n = 300
    rg = make_synthetic(SyntheticSpec(n_traces=n, n_samples=64))
    # 0–100: avanza 0,02 m/traza hacia el norte; 100–150 detenido; 150–300: 0,04 m/traza
    step = np.r_[np.full(100, 0.02), np.zeros(50), np.full(149, 0.04)]
    north = np.r_[0.0, np.cumsum(step)]
    lat = BOGOTA[1] + north / 110_574.0
    rg = rg.replace(x_m=np.arange(n, dtype=float), distance_calibrated=False,
                    gps=GpsTrack(lon=np.full(n, BOGOTA[0]), lat=lat, elev_m=np.full(n, 2600.0)))
    out = get_step("distance").apply(rg, {"mode": "gps", "gps_smooth": 1, "dx_m": 0.05})
    assert out.distance_calibrated
    assert out.x_m[-1] == pytest.approx(north[-1], rel=0.01)  # 2 + 5,96 = 7,96 m
    assert np.allclose(np.diff(out.x_m), 0.05)
    with pytest.raises(ValueError, match="GPS"):
        get_step("distance").apply(rg.replace(gps=None), {"mode": "gps"})
