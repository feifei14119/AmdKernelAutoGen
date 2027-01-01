"""Offline checks of the provider boundary. No probe is launched."""

import json
import subprocess
import sys
from pathlib import Path

from .common import GFX

ROOT = Path(__file__).resolve().parent


def test_registry_and_sources():
    projects = json.loads((ROOT.parent / "registry.json").read_text())["projects"]
    assert projects["gpu_sim_prob"]["status"] == "active"
    for name in ("issue_trace", "wmma_issue", "lds_residency"):
        assert projects[name]["status"] == "retired"
        assert projects[name]["replacement"] == "gpu_sim_prob"


def test_explicit_gpu_and_output_protection(tmp_path):
    cmd = [
        sys.executable,
        "-B",
        "-m",
        "hw_prob.gpu_sim_prob",
        "suite",
        "--out",
        tmp_path / "missing",
    ]
    assert subprocess.run(cmd, cwd=GFX, capture_output=True).returncode == 2
    assert not (tmp_path / "missing").exists()
    cmd[-1] = tmp_path
    assert subprocess.run([*cmd, "--gpu"], cwd=GFX, capture_output=True).returncode != 0
    assert not list(tmp_path.iterdir())


def test_mixed_sweep(tmp_path):
    from . import mixed
    import pytest

    panel = mixed.cases()
    assert len({key for key, _ in panel}) == len(panel)
    assert mixed.generate(4).count("HW_REG_SHADER_CYCLES") == 2 * len(panel)
    for pattern, split in panel:
        assert split in ("train", "holdout")
        assert pattern.count("M") <= 9 and pattern.count("G") <= 4
        assert pattern.count("D") <= 12 and pattern.count("S") <= 8
        assert "G" not in pattern or pattern.rindex("V") > pattern.rindex("G")
    f = tmp_path / "ticks"
    f.write_text("16 0 1\n")
    with pytest.raises(ValueError):
        mixed.analyze(f, 4)


def test_pressure_sweep(tmp_path):
    from . import mixed

    panel = mixed.cases(True)
    assert len(set(p for p, _ in panel)) == len(panel)
    assert mixed.generate(4, True).count("HW_REG_SHADER_CYCLES") == 2 * len(panel)
    for pattern, split in panel:
        assert split in ("train", "holdout")
        assert pattern.count("M") <= 9 and pattern.count("G") <= 4
        assert pattern.count("D") <= 12 and pattern.count("S") <= 12
        assert "G" not in pattern or pattern.rindex("V") > pattern.rindex("G")
    ticks = tmp_path / "ticks"
    ticks.write_text(
        "".join(
            f"{n} {j}" + f" {32 * n + 16}" * (48 * len(panel)) + "\n"
            for n in (64, 192, 320)
            for j in range(6)
        )
    )
    assert all(r["stable"] and r["sclk"] == 32 for r in mixed.analyze(ticks, 1, True))


def test_aligned_cases():
    from . import mixed

    for name, count in [("cuts", 88), ("lengths", 192), ("odd", 96)]:
        panel = mixed.cases(name)
        assert len(panel) == count
        assert mixed.generate(4, name).count(".p2align 7") == count
        for pattern, split in panel:
            assert pattern.count("M") == 9 and pattern.count("D") <= 12
            if name == "odd":
                assert split == "holdout" and pattern.count("D") % 2


def test_execution_training_is_disjoint():
    from . import mixed

    rows = json.loads((ROOT / "calibration/execution.json").read_text())["train"]
    train = {key for key, split in mixed.cases("execution") if split == "train"}
    assert len(rows) == 3 * len(train) == 96
    assert {(x["waves"], x["pattern"]) for x in rows} == {(w, k) for w in (1, 2, 4) for k in train}
    for row in rows:
        pattern = row["pattern"]
        assert pattern.split("/")[1] in ("add", "mul", "exp", "rcp")
        assert pattern.split("/")[2] in ("1", "8")


def test_lds_sync_panels():
    from . import lds_sync, mixed

    seen = set()
    for panel in lds_sync.PANELS:
        cases = mixed.cases(panel)
        text = mixed.generate(4, panel)
        assert text.count("HW_REG_SHADER_CYCLES") == 2 * len(cases)
        for name, split in cases:
            seq = tuple(mixed.body(name))
            assert seq not in seen
            seen.add(seq)
            assert split == ("train" if panel in ("drain", "join", "compute") else "holdout")
            assert "s_barrier" in seq and seq[-5] == "s_waitcnt lgkmcnt(0)"
            width = int(name.split("/")[1])
            assert f"v_lshlrev_b32 v5, {width.bit_length()-1}, %[tid]" in text
            for op in seq:
                if op.startswith("ds_"):
                    offset = int(op.split("offset:")[1])
                    assert offset + width * 128 <= 65536
                    assert (offset >= 32768) == op.startswith("ds_store")


def test_dispatch_panels():
    from . import dispatch, mixed
    observed = set()
    for panel in dispatch.PANELS:
        cases = mixed.cases(panel)
        assert cases == mixed.cases(panel)
        for key, split in cases:
            assert key not in observed
            observed.add(key)
            shape = key.split("/")[2]
            assert split == ("holdout" if panel in ("dispatch-blind","dispatch-transfer","dispatch-confirm") else "train")
            assert shape.count("D") <= 12 and shape.count("M") <= 9
            lines = list(mixed.body(key))
            assert sum(op.startswith("ds_load") for op in lines) == shape.count("D")
            assert lines[-1] == "s_cbranch_scc1 .Lwindow"
            if "g" in shape:
                assert "s_waitcnt vmcnt(0)" in lines
        assert mixed.generate(4,panel).count(".p2align 7") == len(cases)


def test_ingress_panels():
    from . import ingress, mixed

    for panel in ingress.PANELS:
        cases = mixed.cases(panel)
        assert len(cases) == len(set(cases)) and cases == mixed.cases(panel)
        assert "#define SAVE_PHASE 1" in mixed.generate(4, panel)
        for key,_ in cases:
            _,width,ops,remain,delay = key.split("/")
            assert ops.count("D") <= 24 and ops.count("M") <= 4
            assert 0 <= int(remain) < ops.count("D") and 0 <= int(delay) <= 12
            assert len(ingress.preclock(key)) == 34
            lines = list(ingress.instructions(key))
            assert len(lines) == len(ops)
            if "C" in ops:
                assert lines[ops.index("C")-1] == "s_waitcnt lgkmcnt(0)"
            if "P" in ops:
                assert lines[ops.index("P")] == f"s_waitcnt lgkmcnt({remain})"
