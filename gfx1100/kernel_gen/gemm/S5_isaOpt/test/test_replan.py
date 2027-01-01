"""Evidence replay and a real CPU-only archive round trip."""
from pathlib import Path
import subprocess
import sys

import pytest

from asm_opt.core import read, save, sha
from workflow import replan

ROOT = Path(__file__).resolve().parents[2]


def test_all_paths_and_all_representatives_required():
    a = dict(ratios=[1.5, 1.6])
    assert replan.structural([a], .25) == 1.5
    for x in (dict(ratios=[1, 2]), dict(ratios=[1.25]), {}, dict(ratios=[])):
        assert replan.structural([a, x], .25) is None


def test_archive_roundtrip(tmp_path, monkeypatch):
    from S3_asm.generate import admit
    from gpu_sim.profile import load
    from S5_isaOpt.online import configuration
    from scheduler.replan import extend

    plan = tmp_path / "plan.json"
    subprocess.run([
        sys.executable, "-B", ROOT / "S1_design/gemm_design.py", "--mode", "peek-perf",
        "--portfolio", "--synthesize", "--materialize-seeds", "--waves-per-tg", "2",
        "--wave-m", "32", "--wave-n", "32", "--evaluations", "64", "--json", plan,
    ], check=True, cwd=tmp_path, stdout=subprocess.DEVNULL)
    data = read(plan)
    lower = next(r for r in read(plan.with_suffix(".candidates.json"))["candidates"]
                 if r["ranks"]["nominal"] > 1)
    with pytest.raises(ValueError, match="frontier"):
        extend(plan, data, lower["id"])
    orig = sha(plan)
    cfg = read(ROOT / "S5_isaOpt/config/online_joint.json")
    cfg["online"]["periodic_seeds"] = 3
    preset = tmp_path / "preset.json"
    save(preset, cfg)
    profile = load()
    queue = data["validation_order"]
    old = replan.preview
    assert old(plan, data, queue[0], configuration(preset, len(queue)), profile)["ratios"]
    # Exercise both outcomes with synthetic model evidence and real Design, ASM and Flat.
    def pressure(path, candidates, symbol, config, profile):
        report = old(path, candidates, symbol, config, profile)
        report["ratios"] = [2 if symbol in queue else 1]
        return report
    monkeypatch.setattr(replan, "preview", pressure)
    assert replan.preflight(plan, data, profile, preset, {"max_gpu":len(queue)}) == data
    assert sha(plan) == orig
    expanded = replan.preflight(plan, data, profile, preset, {})
    assert expanded["validation_order"][:-1] == queue
    assert expanded["candidates"][:-1] == data["candidates"]
    assert sha(plan.with_suffix(".initial.json")) == orig
    assert expanded == read(plan)
    for symbol in expanded["validation_order"]:
        assert admit(plan, expanded, symbol).pipe["waves_per_tg"] == 2
