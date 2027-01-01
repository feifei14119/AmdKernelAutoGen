import subprocess
import sys

import pytest
from gpu_sim.api import analyze, batch, requests
from gpu_sim.profile import GFX, ROOT, load, read
from gpu_sim.web import render


def example(k):
    return read(ROOT / "examples" / f"{k}.json")


def test_launch():
    assert analyze(example("residency"))["capacity"] == 5
    assert analyze(example("stream"))["period"] > 100
    with pytest.raises(ValueError):
        analyze(dict(example("core"), groups=3), base=ROOT / "examples")
    with pytest.raises(ValueError):
        analyze(dict(assembly="v_add_unknown v0, v1, v2"))
    with pytest.raises(ValueError):
        analyze(dict(assembly="v_mov_b32 v4, 1", vgpr=4))
    with pytest.raises(ValueError):
        analyze(dict(assembly=".wavefront_size: 64\nv_mov_b32 v4, 1"))
    assert requests(dict(load(), matrix=None))[0]["probe"] == "gpu_sim_prob"


def test_advisory():
    cache = {}
    items = example("batch")
    items["bad"] = dict(assembly="v_bad")
    r = batch(items, cache=cache)
    assert len(cache) == 2 and len(r["retained"]) == 3
    assert batch(items, cache=cache) == r and r["advisory_only"]
    assert r["retained"][-1]["status"] == "unsupported"


def test_identify():
    s = example("identify")
    r = analyze(s)
    assert r["next_experiment"]["input"] == "publish"
    s["observations"] = r["predictions"]["late"]
    assert analyze(s)["survivors"] == ["late"]
    s["observations"]["control"] = 1000
    assert analyze(s)["status"] == "contradicted"


def test_recurrence():
    s = example("design")
    r = analyze(dict(s, recurrences=[{"from": "C", "to": "B", "distance": 2}]))
    assert r["steady_interval_bound"] == pytest.approx(50)
    assert r["lower_bound"] == 100


def test_cli(tmp_path):
    path = tmp_path / "out.json"
    cmd = [
        sys.executable,
        "-B",
        "-m",
        "gpu_sim",
        "run",
        "gpu_sim/examples/core.json",
        "--html",
        tmp_path / "web.html",
        "-o",
        path,
    ]
    subprocess.run(cmd, cwd=GFX, check=True)
    assert subprocess.run(cmd, cwd=GFX).returncode == 2
    assert read(path)["counts"]["matrix"] == 72
    r = analyze(dict(assembly="v_mov_b32 v0, 1"), detail=True)
    r["events"][0]["text"] = "</script><script>alert(1)"
    assert "</script><script>" not in render(r)
    assert analyze(example("att"))["unit"] == "ATT ticks"


def test_no_implicit_operator_path_or_units():
    from gpu_sim.isa import parse

    text = "s_mov_b32 s3, 0\n.Lquad129:\ns_cbranch_scc1 .Lsteady1\n.Lsteady1:\ns_branch .Lquad129"
    with pytest.raises(ValueError, match="branch choice"):
        parse(text)
    with pytest.raises(ValueError, match="branch choice"):
        parse(text.replace("quad129", "test"))
    op = "v_wmma_f32_16x16x16_f16 v[80:87], v[16:23], v[24:31], v[80:87]\n"
    spec = dict(assembly=".Lquad129:\n" + op * 72 + "s_branch .Lquad129")
    assert analyze(spec)["configuration"]["steps"] == 1
    assert analyze(dict(spec, steps=3))["configuration"]["steps"] == 3


def test_sensitivity_never_ranked():
    spec = dict(assembly="v_add_f32 v8, v8, v9")
    diag = dict(spec, split_sensitivity=True)
    result = batch(dict(default=spec, experiment=diag))
    assert result["order"] == result["tied_best"] == ["default"]
    assert result["retained"][1]["status"] == "diagnostic_only"
    assert batch(dict(experiment=diag))["order"] == []


@pytest.mark.parametrize("option", [
    {"dispatch_experiment": name}
    for name in ("credit", "paired", "calendar", "tiered", "coupled", "pressure")
] + [dict(split_sensitivity=True), dict(ordered_lds_dispatch=True),
     dict(ordered_lds_dispatch=True, dispatch_experiment="credit")])
def test_experiment_isolation(option):
    src = "\n".join([f"ds_load_b128 v[{i}:{i+3}], v120" for i in (40, 44, 48)] + [
        "v_wmma_f32_16x16x16_f16 v[16:23], v[0:7], v[8:15], v[16:23]", "s_waitcnt 0"])
    spec = dict(assembly=src)
    test = dict(spec, **option)
    row = analyze(test)
    assert set(row["diagnostics"]) == set(option)
    assert row["status"] == "diagnostic_only"
    assert not row["promotion"] and not row["advisory_rank"]
    result = batch(dict(test=test, control=spec))
    assert result["order"] == result["tied_best"] == ["control"]
    assert len(result["retained"]) == 2
    assert not batch(dict(test=test))["order"]
