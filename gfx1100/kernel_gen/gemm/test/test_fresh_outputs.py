"""Lifecycle tests use a private tree, never the operator's real stage results."""

import pytest

from workflow import clean


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "repo/gfx1100/kernel_gen/gemm"
    monkeypatch.setattr(clean, "ROOT", root)
    monkeypatch.setattr(clean, "ARCHIVES", tmp_path / "archive")
    for stage in (*clean.STAGES, "peekperf_regression"):
        folder = root / stage / "out"
        folder.mkdir(parents=True)
        (folder / ".generated").write_text("123")
    return root


@pytest.mark.parametrize("mode", ["manual", "online"])
def test_fresh_all_stages(workspace, mode):
    archived = workspace / "out/program/run.sh"
    archived.parent.mkdir(parents=True)
    archived.write_text("keep")
    src = workspace / "S1_design/out/plan.json"
    src.write_text("explicit")
    outside = workspace / "peekperf_regression/out/.generated"
    (workspace / "S3_asm/out/old-link").symlink_to(outside)
    args = dict(plan=src)
    clean.fresh(mode, preview=True)
    assert src.exists()
    from S5_isaOpt import source_guard
    with source_guard.observe(workspace):
        archive = clean.fresh(mode, inputs=args)
    assert archived.read_text() == "keep"
    assert outside.read_text() == "123"
    assert args["plan"].read_text() == "explicit"
    for stage in clean.STAGES:
        assert not (workspace / stage / "out").exists()
        assert (archive / "files" / stage / "out/.generated").read_text() == "123"


def test_offline_preserves_online(workspace):
    paths = ["S5_isaOpt/out/offline", "S1_design/out/isa_opt-123",
             "S2_hip/out/isa_opt-123", "S3_asm/out/isa_opt-123"]
    for path in paths:
        (workspace / path).mkdir()
    clean.fresh("offline")
    assert all(not (workspace / path).exists() for path in paths)
    assert all((workspace / stage / "out/.generated").exists() for stage in clean.STAGES)


def test_fresh_rejects_unmanaged_report_and_link(workspace):
    marker = workspace / "S7_report/out/.generated"
    marker.rename(marker.with_name("private"))
    with pytest.raises(ValueError, match="unmanaged report"):
        clean.fresh("online")
    marker.write_text("123")
    folder = workspace / "S2_hip/out"
    folder.rename(folder.with_name("private"))
    folder.symlink_to(workspace / "peekperf_regression/out")
    with pytest.raises(ValueError, match="linked stage"):
        clean.fresh("online")
    assert (workspace / "S1_design/out/.generated").exists()


def test_online_cleanup_runs_only_for_managed_fresh(workspace, monkeypatch):
    from workflow import online
    from S5_isaOpt import workpoint
    monkeypatch.setattr(online, "ROOT", workspace)
    config = workspace / "isa.json"
    config.write_text("{}")
    monkeypatch.setattr(online, "search_config", lambda *args: config)
    def stop(*args, **kwargs):
        raise RuntimeError("before GPU")
    monkeypatch.setattr(workpoint, "measure", stop)
    marker = workspace / "S5_isaOpt/out/.generated"
    assert online.main(["fresh", "--dry-run"]) == 0 and marker.exists()
    for argv in (["optimize"], ["fresh", "--out", str(workspace.parent / "external")]):
        with pytest.raises(RuntimeError, match="before GPU"):
            online.main([*argv, "--gpu"])
        assert marker.exists()
    with pytest.raises(RuntimeError, match="before GPU"):
        online.main(["fresh", "--gpu"])
    assert not marker.exists()
