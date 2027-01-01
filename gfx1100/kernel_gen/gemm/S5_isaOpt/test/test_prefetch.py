"""No compiler, device, prior plans or captured timings needed."""

from pathlib import Path
from time import monotonic
from types import SimpleNamespace

import pytest

from S5_isaOpt import prefetch as pf
from asm_opt.online import schedule
from S5_isaOpt.online import configuration
from S5_isaOpt.test.test_drain_join import synthetic

PRESET = Path(__file__).resolve().parents[1] / "config/default.json"


def context(**overrides):
    cfg = {
        "first_round_fast": 100,
        "batches": [8],
        "max_fast": 300,
        "max_gpu": 24,
        "prefetch_workers": 2,
    }
    cfg.update(overrides)
    return {"config": configuration(PRESET, 3, cfg), "queue": list("abc")}


def test_frozen_first_sweep_even_with_unused_quota():
    c = context()
    cfg = c["config"]
    records = []
    for s in c["queue"]:
        task, _ = schedule(cfg, c["queue"], records, 100000)
        assert task == (s, [], 0, 8, 100)
        record = {
            "symbol": s,
            "stats": {
                "fast": 50,
                "prefetch": {
                    "ticket": pf.ticket(c, s, 8, 100),
                    "status": "serial",
                    "effort": 0,
                },
            },
            "rows": [{}],
            "gain": 0,
            "rate": 1,
            "round": 0,
        }
        records.append(record)
        pf.audit(c, records)
    with pytest.raises(ValueError, match="order"):
        pf.audit(c, records[::-1])
    with pytest.raises(ValueError, match="quota"):
        pf.audit(context(seed=127), records)
    with pytest.raises(ValueError, match="quota"):
        pf.audit(context(first_round_fast=88), records)
    # With no fixed cap the previous adaptive allocation is untouched.
    assert (
        schedule(context(first_round_fast=0)["config"], list("abc"), records[:1], 0)[0][
            -1
        ]
        == 125
    )


def test_guards():
    assert pf.width(context()["config"], 3) == 2
    for kw in [
        {"prefetch_workers": 0},
        {"first_round_fast": 0},
        {"max_fast": 299},
        {"max_gpu": 23},
        {"hints": ["x"]},
        {"references": {"s": 1}},
    ]:
        assert pf.width(context(**kw)["config"], 3) == 0
    for kw in [
        {"prefetch_workers": True},
        {"prefetch_workers": 5},
        {"first_round_fast": -1},
        {"prefetch_seconds": 0},
    ]:
        with pytest.raises(ValueError):
            context(**kw)


def test_composed_control_recreated_and_drift_rejected():
    source = synthetic()
    source.mapped.base.cand = {"plan_sha256": "frozen"}
    rows, stats = source.generate([], 0, 1, 171, 1)
    proof = source.prove(rows[0])[1]
    packet = {
        "ticket": "key",
        "identity": pf.identity(source),
        "rows": rows,
        "stats": stats,
    }
    target = synthetic()
    target.mapped.base.cand = {"plan_sha256": "frozen"}
    assert not target.controls
    restored, _ = pf.restore(target, packet, "key", 1, 1)
    assert target.prove(restored[0])[1] == proof
    with pytest.raises(ValueError, match="budget"):
        pf.restore(target, packet, "key", 1, 0)
    target.mapped.base.cand["plan_sha256"] = "changed"
    with pytest.raises(ValueError, match="input"):
        pf.restore(target, packet, "key", 1, 1)


def test_spawn_timeout_and_changed_quota_release_slots(tmp_path):
    import time

    c = context()
    queue = pf.FirstRound(tmp_path, None, {}, c)
    for n, reason in [(8, "timeout"), (9, "changed")]:
        proc = pf.mp.get_context("spawn").Process(
            target=time.sleep, args=(30,), daemon=True
        )
        proc.start()
        path = tmp_path / ("proposal-" + pf.ticket(c, "a", 8, 100) + ".json")
        queue.pending["a"] = path, proc, monotonic() - 1
        assert queue.take(SimpleNamespace(symbol="a"), n, 100) == (None, reason)
        assert not queue.pending
    queue.close()


def test_bounded_resume_window(monkeypatch, tmp_path):
    c = context()
    q = pf.FirstRound(tmp_path, None, dict.fromkeys("abc"), c)
    seen = []

    class Job:
        def __init__(self, target, args, daemon):
            assert target is pf.produce and daemon
            seen.append(args[4:])

        def start(self):
            pass

        def is_alive(self):
            return False

        def join(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(pf.mp, "get_context", lambda kind: SimpleNamespace(Process=Job))
    q.fill([{"symbol": "a"}], "b")
    q.fill([{"symbol": "a"}], "b")
    assert seen == [("c", 8, 100)]
    q.close()
    assert not q.pending
