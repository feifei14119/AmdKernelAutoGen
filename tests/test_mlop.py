from pathlib import Path
import json
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

from harness import checkpoint, core
from harness.adapters import mlop, mlop_cross


def test_projection_matches_inventory_and_hides_prior_performance():
    plans = mlop.budgets(full=True)
    assert [p["key"] for p in plans] == [
        row["problem_id"] for row in mlop.records(mlop.STUDY / "final-audit.csv")]
    assert all(p["count"] > 0 and p["rounds"] > 0 for p in plans)
    for plan in plans:
        assert not {"winner", "co_sha256", "ratio", "new_us", "old_us"}.intersection(plan)
        assert bool(plan["options"]) == (plan["stage"] == "waves")


def test_raw_panel(tmp_path):
    p = dict(m=3,n=4,k=5,lda=5,ldb=5,ldc=4,dtype="fp16",output="fp32",layout="rcr")
    folder = tmp_path
    panel = dict(clock="auto", accumulator="fp32", verified=True, device="sample", ring=17, warm=136,
                 rounds=2, mnk=[3,4,5], ld=[5,5,4], dtype="fp16", output="fp32", layout="rcr",
                 index=["a","b"], arms={"a":dict(samples_us=[1,4], median_us=2.5, checked=24, max_abs=0, max_scaled=0),
                                         "b":dict(samples_us=[2,3], median_us=2.5, checked=24, max_abs=0, max_scaled=0)})
    mlop.write(folder / "summary.json", panel)
    raw = folder / "samples.csv"
    raw.write_text("round,arm,us\n0,0,1\n0,1,2\n1,1,3\n1,0,4\n")
    assert mlop.validate_panel(folder, p, 2) == panel
    raw.write_text(raw.read_text().replace("1,1,3","1,0,3"))
    with pytest.raises(ValueError, match="sample drift"):
        mlop.validate_panel(folder, p, 2)


def test_paired_noise_and_reversal():
    def sample(a,b):
        return {"arms":{"ours":{"samples_us":[a]*3},"previous":{"samples_us":[b]*3}}}
    panels = dict(aa=sample(100,101), ab=sample(100,108), ba=sample(108,100))
    assert mlop_cross.classify(panels)["judgment"] == "regressed"
    panels["ba"] = panels["ab"]
    assert mlop_cross.classify(panels)["judgment"] == "unresolved"
    panels["ba"] = sample(108,100)
    panels["aa"] = sample(100,109)
    assert mlop_cross.classify(panels)["judgment"] == "unresolved"


@pytest.mark.parametrize("tamper", ["none","receipt","gap","started","device","tools"])
def test_crash_recovery(tmp_path, monkeypatch, tamper):
    monkeypatch.setattr(checkpoint.snapshot, "verify", lambda *args, **kwargs: None)
    first, second = "case-001", "case-002"
    project = SimpleNamespace(prepare_cases=lambda gate,path:{first:1, second:2},
                              check_case=lambda *args:None)
    info = dict(revision="source")
    home = tmp_path
    def start(previous=None):
        run = uuid4().hex
        folder = home / "runs" / run
        folder.mkdir(parents=True)
        out = home / "artifacts" / run
        out.mkdir(parents=True)
        tool = "changed" if previous and tamper=="tools" else "ok"
        pci = "changed" if previous and tamper=="device" else "same"
        mlop.write(folder / "device.jsonl", dict(phase="identity", pci=pci))
        meta = dict(output=str(out), scope=info, tools=tool,
                    snapshot=dict(source_sha256="sha", writable=[]))
        return run, out, checkpoint.watch(home, folder, "task", "mlop", meta, project, home, previous)

    run, out, watch = start()
    with watch:
        (out / first).mkdir()
        mlop.write(out / first / "complete.json", {"case":1})
    assert core.interrupted(home, "task", info, "mlop") == run
    assert core.interrupted(home, "other", info, "mlop") is None
    if tamper == "receipt":
        (out / first / "complete.json").write_text("changed")
    if tamper == "gap":
        (home / "checkpoints" / run / (first+".json")).unlink()
    if tamper == "started":
        (out / second).mkdir()
        (out / second / "search.log").touch()
    newrun, newout, resumed = start(run)
    if tamper != "none":
        with pytest.raises(ValueError), resumed:
            pytest.fail("untrusted checkpoint resumed")
    else:
        with resumed:
            assert mlop.data(newout / first / "complete.json") == {"case":1}
            assert not (newout / second).exists()
        assert core.interrupted(home, "task", info, "mlop") == newrun


@pytest.mark.parametrize("comparison", [False, True])
def test_cold_source_view(tmp_path, comparison):
    import subprocess
    from harness import sandbox
    from harness.adapters import gfx1100
    root = tmp_path / "root"
    out = tmp_path / "output"
    root.mkdir()
    out.mkdir()
    view = gfx1100.source_view(root, "mlop", comparison=comparison)
    for name in view["sources"]:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    for name in view["revisions"]:
        git = root / name / ".git"
        git.mkdir(parents=True)
        (git / "HEAD").write_text("a"*40 + "\n")
        (git / "objects").mkdir()
        (git / "objects/private").touch()
    study = "gfx1100/mlop/gemm/llm_study/"
    hidden = [".git/config", "gfx1100/kernel_gen/gemm/out/secret", "gfx1100/mlop/gemm/kernels.csv",
              "gfx1100/mlop/gemm/out/answer", "gfx1100/kernel_gen/gemm/peekperf_regression/records/winner",
              *[study + name for name in ("performance.csv", "final-audit.csv", "reproduction/p0/audit.csv")]]
    for name in hidden:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).touch()
    command = ["bash", "-euc", """
for item in "$@"; do test ! -e "$item"; done
test ! -e .git
test -f gfx1100/mlop/gemm/llm_study/rematch.py
test ! -e gfx1100/kernel_gen/gemm/S6_bench/llama.cpp/.git/objects/private
git -C gfx1100/kernel_gen/gemm/S6_bench/llama.cpp rev-parse HEAD
""", "test", *hidden]
    subprocess.run(sandbox.prepare(root, out, command, **view), check=True)


def test_panel_precision_and_identity(tmp_path):
    mlop.write(tmp_path / "summary.json", dict(ring=20, clock="auto", verified=True, accumulator="fp16"))
    with pytest.raises(ValueError, match="workload"):
        mlop.validate_panel(tmp_path, {}, 2)
    panel = dict(index=["a"], candidates={"a":dict(sha256="changed")})
    with pytest.raises(ValueError, match="identity"):
        mlop._bind(panel, {"a":dict(co_sha256="expected")}, ["a"])


def test_regression_selection(tmp_path):
    from harness.adapters import gfx1100
    plans = mlop.budgets()
    full = mlop.budgets(full=True)
    assert plans == [full[i - 1] for i in (11, 16, 27, 40, 50, 94, 103)]
    for axis in "mnk":
        values = [p["problem"][axis] for p in full]
        assert {min(values), max(values)} <= {p["problem"][axis] for p in plans}
    peak = max(mlop.records(mlop.STUDY / "performance.csv"), key=lambda r: float(r["ours_TFLOPS"]))
    assert peak["problem_id"] in {p["key"] for p in plans}
    cases = gfx1100.prepare_cases("mlop", tmp_path)
    assert list(cases.values()) == plans == mlop.data(tmp_path / "budgets.json")
    with pytest.raises(ValueError, match="partial reproduction"):
        gfx1100.validate_output("mlop", tmp_path)


def test_regression_runner_uses_only_selected_cases(tmp_path, monkeypatch):
    plans = mlop.budgets()
    seen = []
    monkeypatch.setattr(mlop, "evaluate", lambda study, case, plan, cc: seen.append(plan))
    monkeypatch.setattr(sys, "path", sys.path.copy())
    mlop.write(tmp_path / "budgets.json", plans)
    mlop.reproduce(mlop.STUDY, tmp_path)
    assert seen == plans
    (tmp_path / "budgets.json").write_text(json.dumps(plans[:-1]))
    with pytest.raises(ValueError, match="selection mismatch"):
        mlop.reproduce(mlop.STUDY, tmp_path)
