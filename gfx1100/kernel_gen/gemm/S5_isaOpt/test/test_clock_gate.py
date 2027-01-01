from contextlib import nullcontext
import pytest
from clock_control import lease
from workflow import online as cli
from asm_opt.core import read


@pytest.fixture(autouse=True)
def isolated_cli(monkeypatch):
    # All outputs are external tmp_path fixtures, never lock a live workflow.
    monkeypatch.setattr(cli.clean, "locked", nullcontext)
    monkeypatch.delenv("GFX1100_STANDARD_MHZ", raising=False)
    monkeypatch.setenv("GFX1100_CLOCK_POLICY", "manual")


@pytest.mark.parametrize("mode", ["fresh", "optimize"])
def test_lock_before_creation(monkeypatch, tmp_path, mode):
    out = tmp_path / "run"
    monkeypatch.setattr(lease, "SOCKET", str(tmp_path/"missing"))
    monkeypatch.setattr(lease.os, "geteuid", lambda: 1000)
    args = [mode, "--gpu", "--out", str(out)]
    assert cli.main(args + ["--dry-run"]) == 0
    with pytest.raises(RuntimeError, match="lock required"):
        cli.main(args)
    assert not out.exists()


def test_publication_requires_restoration(tmp_path, monkeypatch):
    from workflow import baseline
    out = tmp_path / "run"
    key = dict(pci="0000:03:00.0", mhz=dict(sclk=500, mclk=1249, fclk=2301))
    seen = []
    def guarded(device, root, task, resume):
        assert root == out and device == 0
        task(key)
        assert read(out / "job.json")["clock_lock"] == key
        raise RuntimeError("restore failed")
    monkeypatch.setattr(lease, "guarded", guarded)
    monkeypatch.setattr(baseline, "run", lambda *args: seen.append("baseline"))
    monkeypatch.setattr(cli, "run", lambda plan,*args: seen.append(plan))
    monkeypatch.setattr(cli, "publish", lambda *args,**kw: pytest.fail())
    with pytest.raises(RuntimeError, match="restore failed"):
        cli.main(["fresh","--gpu","--out",str(out)])
    assert seen == ["baseline",out/"baseline/design/plan.json"]


def test_effective_clock_mismatch():
    from asm_opt_plugin.core_worker import check_workpoint
    target = dict(sclk=500, mclk=1249)
    check_workpoint(dict(effective_mhz=489), 1249000000, target)
    for core, mem in [(600,1249000000), (500,0), (500,772000000)]:
        with pytest.raises(ValueError, match="outside lock band"):
            check_workpoint(dict(effective_mhz=core), mem, target)
