"""Cold-start argument policy shared by online, offline and staged launches."""

from pathlib import Path
import sys
import subprocess
import ast

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "S1_design")]
from S1_design.fresh_design import fresh_options
from gemm_types import OP


@pytest.mark.parametrize(
    "args",
    [
        ["--mode", "fixed", "--mnk", "256", "256", "320"],
        ["256", "256", "320"],
        ["256", "255", "320", "--layout", "rcr"],
        ["256", "256", "320", "--layout", "rcr", "--dtype", "bf16"],
        ["--mode=peek-perf", "--representatives", "3"],
        ["--mode", "peek-perf", "--candidates=8"],
        ["--mode=peek-perf", "--group-winners"],
        ["--mode=peek-perf", "--portfolio", "--synthesize=0"],
        ["--mode=peek-perf", "--portfolio", "--dtype=bf16"],
        ["--mode=peek-perf", "--portfolio", "--instruction", OP["fp32"]],
        ["--mode=peek-perf", "--portfolio", "--synthesize", "2", "--products-only"],
    ],
)
def test_explicit_selections_keep_their_semantics(args):
    assert fresh_options(args) == args


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--objective", "steady"],
        ["--objective", "kernel", "256", "256", "320", "--layout", "rcr"],
        ["--objective=steady", "256", "256", "320", "--layout", "rcr"],
        ["256", "256", "320", "--layout", "rcr"],
        ["--mode=fixed", "--layout=rcr", "--mnk", "256", "256", "320"],
        ["--mode=peek-perf", "--portfolio", "--synthesize=3"],
        ["--mode", "peek-perf", "--waves-per-tg", "4", "8", "12"],
        ["--mode", "peek-perf", "--search-space", "my.json", "--synthesize", "8"],
    ],
)
def test_unified_default_is_idempotent(args):
    result = fresh_options(args)
    assert result[: len(args)] == args
    for flag in ("--portfolio", "--synthesize", "--materialize-seeds"):
        assert sum(x.partition("=")[0] == flag for x in result) == 1
    assert fresh_options(result) == result


@pytest.mark.parametrize("entry", [[], ["online"], ["offline"]])
def test_preview_uses_the_same_design(entry):
    cmd = [sys.executable, "-B", "workflow.py", *entry, "fresh", "--dry-run"]
    out = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, check=True)
    label = "Design " if entry else "输入 "
    shown = next(
        line.removeprefix(label)
        for line in out.stdout.splitlines()
        if line.startswith(label)
    )
    assert ast.literal_eval(shown) == fresh_options([])
