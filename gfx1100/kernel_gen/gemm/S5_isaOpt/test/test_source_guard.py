"""CPU-only source races, including edits invisible to final SHA checks."""
import shutil
import subprocess
import sys

import pytest

from S5_isaOpt import source_guard as guard
from S5_isaOpt.online import ROOT


@pytest.mark.parametrize("rel", [
    "S1_design/new_design.py", "S2_hip/templates/source.hip.inc",
    "S3_asm/templates/source.s.in", "S7_report/offline.py",
    "S5_isaOpt/prefetch.py", "workflow/online.py",
])
def test_concurrent_edit_after_import_and_restoration(tmp_path, rel):
    root = tmp_path / "copy/gfx/kernel_gen/gemm"
    target = root / rel
    target.parent.mkdir(parents=True)
    if not rel.endswith("new_design.py"):
        target.write_text("original")
    external = tmp_path / "checkout"
    shutil.copytree(root, external)
    edit = """import sys
from pathlib import Path
p = Path(sys.argv[1])
old = p.read_bytes() if p.exists() else None
p.write_bytes(b'other')
if old is None: p.unlink()
else: p.write_bytes(old)
"""
    # A live checkout is allowed to change while its independent copy runs.
    with pytest.raises(guard.SourceDrift, match="source changed"):
        with guard.observe(root):
            subprocess.run([sys.executable, "-B", "-c", edit, external / rel], check=True)
            guard.check()
            subprocess.run([sys.executable, "-B", "-c", edit, target], check=True)
            assert not target.exists() or target.read_bytes() == b"original"
            with pytest.raises(guard.SourceDrift, match=target.name):
                guard.check()
            # An optional speculation handler cannot erase the first failure.
    guard.check()


def test_atomic_replace_and_output_isolation(tmp_path):
    root = tmp_path / "gfx/kernel_gen/gemm"
    src = root / "S1_design/core.py"
    src.parent.mkdir(parents=True)
    src.write_text("old")
    (root / "S7_report").mkdir()
    with guard.observe(root):
        for name in ["S1_design/__pycache__", "S7_report/out", ".workflow", "S1_design/out"]:
            folder = root / name
            folder.mkdir(parents=True)
            (folder / "result.py").write_text("generated")
            shutil.rmtree(folder)
        guard.check()
    with pytest.raises(guard.SourceDrift):
        with guard.observe(root):
            new = src.with_suffix(".tmp")
            new.write_bytes(src.read_bytes())
            new.replace(src)


def test_dry_run_without_device():
    import os
    env = dict(os.environ, HIP_VISIBLE_DEVICES="-1", ROCR_VISIBLE_DEVICES="-1")
    run = subprocess.run([sys.executable, "-B", ROOT / "workflow.py", "online", "--dry-run"],
                         env=env, check=True, capture_output=True, text=True)
    assert "peek-perf" in run.stdout and "online_joint.json" in run.stdout


def test_snapshot_receipt_can_not_be_removed_from_new_summary():
    from S5_isaOpt.diagnostics.online_report import verify_source
    old = dict(tools="a"*64)
    new = dict(old, source_guard=guard.VERSION)
    verify_source(old, {})
    verify_source(new, old)
    for context, summary in [(new, {}), (new, dict(tools="b"*64)), (old, old),
                             (dict(new, source_guard="future"), old)]:
        with pytest.raises(ValueError, match="snapshot drift"):
            verify_source(context, summary)


@pytest.mark.parametrize("action", ["status", "verify", "report"])
def test_non_search_commands_do_not_watch(action, monkeypatch):
    import sys
    import runpy
    from workflow import online

    def unexpected(*args):
        pytest.fail("read-only command started a live source watch")

    calls = []
    monkeypatch.setattr(guard, "observe", unexpected)
    monkeypatch.setattr(online, "main", lambda args: calls.append(args))
    monkeypatch.setattr(sys, "argv", ["workflow.py", "online", action])
    monkeypatch.setattr(sys, "path", list(sys.path))
    runpy.run_path(str(ROOT / "workflow.py"))["main"]()
    assert calls == [[action]]
