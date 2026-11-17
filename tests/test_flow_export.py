import json
import time

import numpy as np
import pytest
from PIL import Image

from softradar.core.synthetic import SyntheticSpec, make_synthetic
from softradar.export.figure import FigureOptions, export_figure
from softradar.processing.base import get_step
from softradar.processing.flow import Flow, FlowRunner, StepConfig


def _flow(rg):
    ids = ["time_zero", "dewow", "background", "bandpass", "gain_sec"]
    return Flow([StepConfig(i, get_step(i).defaults(rg)) for i in ids])


def test_flow_equals_sequential_application():
    rg = make_synthetic(SyntheticSpec(wow_amp=2.0, noise=0.01))
    flow = _flow(rg)
    out = FlowRunner().run(rg, flow)
    ref = rg
    for s in flow.steps:
        ref = get_step(s.step_id).apply(ref, s.params)
    assert np.array_equal(out.data, ref.data)


def test_flow_cache_reuses_prefix_and_respects_disable():
    rg = make_synthetic()
    flow = _flow(rg)
    runner = FlowRunner()
    runner.run(rg, flow)
    first = runner._cache[2][1]
    flow.steps[-1].params["rate"] = 5.0
    runner.run(rg, flow)
    assert runner._cache[2][1] is first  # no se recalculó el prefijo
    flow.steps[2].enabled = False
    out = runner.run(rg, flow, upto=3)
    assert out is runner._cache[1][1]  # paso desactivado = identidad


def test_flow_json_roundtrip():
    rg = make_synthetic()
    flow = _flow(rg)
    flow.steps[1].enabled = False
    d = json.loads(json.dumps(flow.to_dict()))
    back = Flow.from_dict(d)
    assert [s.to_dict() for s in back.steps] == [s.to_dict() for s in flow.steps]
    assert len(back.describe()) == 4


@pytest.mark.parametrize("ext", [".png", ".tif", ".pdf"])
def test_export_figure(tmp_path, ext):
    rg = make_synthetic()
    flow = _flow(rg)
    out = FlowRunner().run(rg, flow)
    p = tmp_path / f"fig{ext}"
    export_figure(out, str(p), FigureOptions(title="Perfil L001", flow_lines=flow.describe(), dpi=300))
    assert p.stat().st_size > 10_000
    if ext != ".pdf":
        with Image.open(p) as im:
            assert round(im.info["dpi"][0]) == 300
            assert im.size[0] == pytest.approx(25 / 2.54 * 300, rel=0.02)


def test_large_profile_performance():
    """10 000 trazas × 512 muestras con 5 pasos: debe ser interactivo en un Mac Intel."""
    rg = make_synthetic(SyntheticSpec(n_traces=10_000, n_samples=512, dt_ns=0.1, hyperbolas=[], noise=0.1))
    flow = _flow(rg)
    t = time.perf_counter()
    out = FlowRunner().run(rg, flow)
    elapsed = time.perf_counter() - t
    print(f"\n10 000 trazas, 5 pasos: {elapsed:.2f} s")
    assert out.n_traces == 10_000
    assert elapsed < 3.0
