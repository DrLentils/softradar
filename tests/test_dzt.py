import datetime as dt
import struct

import numpy as np
import pytest

from softradar.core.synthetic import SyntheticSpec, make_synthetic
from softradar.io.dzg import gps_track_for, parse_dzg
from softradar.io.dzt import (
    HEADER_SIZE,
    DztError,
    antenna_frequency,
    decode_gssi_date,
    encode_gssi_date,
    header_summary,
    read_dzt,
)
from softradar.io.dzt_writer import write_dzt
from softradar.io.registry import read_any


def test_date_roundtrip():
    d = dt.datetime(2024, 7, 15, 9, 41, 22)
    assert decode_gssi_date(encode_gssi_date(d)) == d
    assert decode_gssi_date(0) is None


@pytest.mark.parametrize(
    "name,f", [("5103", 400), ("3101D", 900), ("51600S", 1600), ("400MHz", 400), ("1,5GHz", 1500), ("", None)]
)
def test_antenna_frequency(name, f):
    assert antenna_frequency(name) == f


def test_roundtrip_single_channel(tmp_path):
    rg = make_synthetic(SyntheticSpec(n_traces=300, n_samples=512, dt_ns=0.1))
    p = tmp_path / "L001.DZT"
    when = dt.datetime(2025, 3, 2, 14, 30, 10)
    write_dzt(p, rg.data, range_ns=51.2, spm=50.0, epsr=6.25, antenna="5103",
              marks=[10, 150, 290], date=when, text="Perfil de prueba")
    (out,) = read_dzt(p)
    assert out.data.shape == (512, 300)
    assert out.dt_ns == pytest.approx(0.1)
    assert out.antenna_mhz == 400
    assert out.distance_calibrated and out.x_m[50] == pytest.approx(1.0)
    assert out.v_m_ns == pytest.approx(0.299792458 / 2.5, rel=1e-5)
    assert list(out.marks) == [10, 150, 290]
    assert out.header["created"] == when
    assert out.header["text"] == "Perfil de prueba"
    # los datos (salvo las 2 primeras muestras) se conservan salvo la cuantización
    c = np.corrcoef(out.data[2:].ravel(), rg.data[2:].ravel())[0, 1]
    assert c > 0.9999
    rows = dict(header_summary(out))
    assert rows["Frecuencia de antena"] == "400 MHz"
    assert rows["Marcas de usuario"] == "3"


def test_no_wheel_means_trace_axis(tmp_path):
    rg = make_synthetic(SyntheticSpec(n_traces=50, n_samples=128))
    p = tmp_path / "a.dzt"
    write_dzt(p, rg.data, range_ns=12.8, spm=0.0)
    (out,) = read_dzt(p)
    assert not out.distance_calibrated
    assert out.x_m[-1] == 49


def test_multichannel(tmp_path):
    nsamp, ntr = 64, 20
    hdr = bytearray(HEADER_SIZE)
    struct.pack_into("<HHHHh", hdr, 0, 0x00FF, 2, nsamp, 16, 0)
    struct.pack_into("<fffff", hdr, 10, 10.0, 0.0, 0.0, 0.0, 32.0)
    struct.pack_into("<H", hdr, 52, 2)
    struct.pack_into("<f", hdr, 54, 9.0)
    hdr[98:102] = b"3101"
    traces = []
    for _ in range(ntr):
        for ch, base in ((0, 1000), (1, 2000)):
            tr = np.full(nsamp, 32768 + base + ch, dtype="<u2")
            traces.append(tr)
    p = tmp_path / "m.dzt"
    p.write_bytes(bytes(hdr) + bytes(hdr) + np.concatenate(traces).tobytes())
    a, b = read_dzt(p)
    assert a.data.shape == (nsamp, ntr) and b.data.shape == (nsamp, ntr)
    assert np.all(a.data == 1000) and np.all(b.data == 2001)
    assert a.dt_ns == pytest.approx(0.5)


def test_bad_file(tmp_path):
    p = tmp_path / "x.dzt"
    p.write_bytes(b"\x00" * 2048)
    with pytest.raises(DztError):
        read_dzt(p)


DZG = """$GSSIS,0,0.00
$GPGGA,120000.00,0436.5820,N,07404.9020,W,1,08,0.9,2600.0,M,0.0,M,,*47
$GSSIS,100,3.00
$GPGGA,120003.00,0436.5830,N,07404.9000,W,1,08,0.9,2601.0,M,0.0,M,,*47
"""


def test_dzg(tmp_path):
    p = tmp_path / "L001.DZG"
    p.write_text(DZG)
    pts = parse_dzg(p)
    assert pts.shape == (2, 4)
    assert pts[0, 2] == pytest.approx(4 + 36.582 / 60)
    assert pts[0, 1] == pytest.approx(-(74 + 4.902 / 60))
    track = gps_track_for(p, 201)
    assert track.elev_m[50] == pytest.approx(2600.5)
    assert track.lat[200] == pytest.approx(pts[1, 2])


def test_registry_attaches_gps(tmp_path):
    rg = make_synthetic(SyntheticSpec(n_traces=101, n_samples=64))
    write_dzt(tmp_path / "L002.DZT", rg.data, range_ns=6.4)
    (tmp_path / "L002.DZG").write_text(DZG)
    (out,) = read_any(str(tmp_path / "L002.DZT"))
    assert out.gps is not None and len(out.gps.lat) == 101
