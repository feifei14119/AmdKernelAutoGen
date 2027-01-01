"""No ROCm, GPU, archived winners or previous measurements required."""
from types import SimpleNamespace

import pytest

from peekperf_regression.diagnostics import cross_core as cc


def test_cadence_and_arm_balance(tmp_path, monkeypatch):
    batches = [tmp_path / "17", tmp_path / "29"]
    rows = [dict(m=3, n=4, k=2, waves=7, rotation={"copies": 11}, clock=1, id=i) for i in range(2)]
    for b in batches:
        (b / "audit").mkdir(parents=True)
        (b / "audit/manifest.json").write_text("{}")
    monkeypatch.setattr(cc, "verified_row", lambda b, d: rows[batches.index(b)])
    monkeypatch.setattr(cc, "current", lambda: None)
    monkeypatch.setenv("GPU_PCI", "")
    calls = []
    args = SimpleNamespace(batches=batches, out=tmp_path / "trial", device=1,
                           pci="0000:00:00.0", blocks=8, reps=3, seed=12)

    def clock(stack, out, device):
        assert device == args.device
        return SimpleNamespace(auto5=True)

    def measure(clk, panel, seed, reps, blocks, folder, invalid_window):
        assert [r["id"] for r in panel] == [0, 0, 1, 1]
        assert reps == args.reps and blocks == args.blocks
        calls.append((seed, folder.name))
        point = dict(gap_us=5000, warmed=132, copies=11, warm_ms=4)
        return [[dict(point=point)] * blocks for _ in panel]

    monkeypatch.setattr(cc, "Clock", clock)
    monkeypatch.setattr(cc, "measure", measure)
    monkeypatch.setattr(cc.subprocess, "run", lambda cmd, check: (args.out / "clock").touch())
    cc.collect(args)
    assert calls == [(12, "short-0"), (13, "short-1")]
    assert cc.read(args.out / "context.json")["protocols"] == {"short": cc.workpoint.SHORT_AUTO}
    assert cc.read(args.out / "context.json")["rows"] == rows
    with pytest.raises(ValueError, match="new external"):
        cc.collect(args)


@pytest.mark.parametrize("field", ["waves", "rotation", "clock", "k"])
def test_mismatched_inputs(field):
    row = dict(m=1, n=2, k=3, clock=4, rotation={}, waves=1)
    with pytest.raises(ValueError, match="incompatible"):
        cc.check_inputs([row, dict(row, **{field: None})])


def test_collector_rejects_legacy_cadence(monkeypatch):
    monkeypatch.setattr("sys.argv", ["cross_core", "a", "b", "--device", "0",
                                    "--pci", "0000:00:00.0", "--out", "unused",
                                    "--protocols", "short", "long"])
    with pytest.raises(SystemExit) as error:
        cc.main()
    assert error.value.code == 2
