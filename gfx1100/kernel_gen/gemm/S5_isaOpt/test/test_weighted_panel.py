"""Exercise fixed-panel accounting and the real raw-stamp replay on CPU."""
from types import SimpleNamespace

import pytest

from asm_opt.core import read
from asm_opt.micro import weighted
from asm_opt_plugin.core_worker import dual_clock
from gpu_sim.profile import load
from S5_isaOpt import online, workpoint
from S5_isaOpt.weighted import ROOT, construct, panel


class Clock:
    def sample(self, row, reps, seed, offset, raw):
        assert reps == 1
        v = row["period"]
        ticks = v // 10
        for tg in range(48):
            raw.write(f"0,{seed},0,{tg},0,{tg},0,0,{v},{ticks},{v}\n")
        envelope = [50000]
        point = dual_clock([v]*48, [ticks]*48, envelope, 100000, 128, 1., 64, 5000, waves=1)
        return dict(p50=v, seed=seed, offset=offset, point=point,
                    envelope_ns=envelope, dispatch=[v])


def test_frozen_panel(tmp_path):
    cfg = online.configuration(ROOT / "S5_isaOpt/config/online_joint.json", 1)
    cfg.update(protocol=workpoint.SHORT_AUTO, final_reps=1)
    rows = [dict(id=k, period=v, prediction=None, rotation=dict(copies=64), waves=1,
                 m=100, n=100, k=100, clock=1000)
            for k, v in zip("ACD", (10000, 8000, 12000))]
    summary = panel(tmp_path, rows, cfg, Clock())
    assert summary["stable"] == [True, True]
    assert summary["arms"] == list("AACD")
    assert summary["measurements"]["C"]["paired_win"]
    assert not summary["measurements"]["D"]["paired_win"]
    assert summary["measurements"]["D"]["cycles"] == 12000


@pytest.mark.parametrize("identity", (True, False))
def test_no_fallback(monkeypatch, tmp_path, identity):
    ids = [0, 1]
    calls = []

    def schedule(*args, **kwargs):
        calls.append(1)
        return (ids if identity else ids[::-1]), {}

    def prove(row):
        raise ValueError("test rejected")

    sp = SimpleNamespace(ids=ids, base=dict(id="asm"), loops=[], model=load(),
                         domain=SimpleNamespace(accepts=lambda seq: True),
                         spec=lambda *args: {}, prove=prove)
    monkeypatch.setattr(weighted, "schedule", schedule)
    row = construct(sp, "D", tmp_path, {})
    assert len(calls) == 1
    evidence = read(tmp_path / "D.json")
    assert evidence["candidates"] == 1
    if identity:
        assert evidence["unchanged"] and row == sp.base
    else:
        assert row is None and evidence["rejected"] == "test rejected"
