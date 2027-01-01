from types import SimpleNamespace as NS

import pytest

from S4_preSchedule import source_hash
from S4_preSchedule import stage


def test_stage_handoff_and_resume(tmp_path, monkeypatch):
    cfg = dict(periodic_seeds=3, max_fast=50, max_gpu=10, trace_policy={"captures": 1})
    base = dict(id="base", source_sha256=source_hash("flat"), plain_sha256="base")
    sp = NS(symbol="test", program=NS(source="flat"),
            prove=lambda r: (NS(source=r["id"]), {}))
    ahead = NS(limit=0, fill=lambda *_: None, close=lambda: None)

    def prepare(space, n, fast):
        assert space is sp and n == 3
        rows = [dict(id=k, plain_sha256=k, source_sha256=source_hash(k), confirmed=True,
                     origin="periodic", cycles=c, confirm=[dict(p50=c)])
                for k, c in [("first", 103), ("best", 92)]]
        log = dict(selected=["first", "best"], requested=n, steps=2,
                   measured=["first", "best"], paths=[dict(target_ii=30)])
        return rows, dict(periodic=log, fast=3, binary_duplicates=0, pool=3, seconds=.3)

    def evaluate(space, hist, n, rnd, fast, ctx, prepared):
        rows, stats, effort = prepared
        assert not hist and not rnd and effort == .3
        return dict(symbol=space.symbol, base=base, round=rnd, rows=rows,
                    stats=stats, elapsed=.5, asm_confirm=[dict(p50=150)])

    monkeypatch.setattr(stage.warm_start, "prepare", prepare)
    records = []
    def run():
        stage.run(cfg, ["test"], records, lambda: 0, evaluate, lambda *_: None,
                  lambda _: (sp, None), tmp_path, ahead, {})
    run()
    target = tmp_path / "preschedule/test/prescheduled.s"
    assert target.read_text() == "best"
    assert records[0]["stats"]["trace_deferred"]
    run()
    assert len(records) == 1
    target.write_text("tampered")
    with pytest.raises(ValueError, match="artifact drift"):
        run()


def test_search_duration_excludes_preschedule_and_supports_legacy():
    stages = [dict(stats=dict(periodic={}), elapsed=2), dict(stats={}, elapsed=3, stage_seconds=4)]
    assert stage.timing(stages) == dict(preschedule=2, search=4)
    with pytest.raises(ValueError):
        stage.timing([dict(stats={}, elapsed=-1)])
