"""Synthetic feedback only. Spawn the actual CPU generator, no GPU or bundle."""

import json

import pytest

from S5_isaOpt import prefetch as pf
from asm_opt.online import schedule
from S5_isaOpt.test.test_drain_join import synthetic
from S5_isaOpt.test.test_prefetch import context


def setup(**overrides):
    options = dict(prefetch_workers=0, round_prefetch_workers=2,
                   round_fast_cap=25, first_round_fast=4, batches=[1, 2, 2],
                   detail=0, race_after=0, adaptive_tail=False)
    options.update(overrides)
    return context(**options)


def make_space(symbol, cfg):
    space = synthetic()
    space.mapped.base.cand = {"plan_sha256": "frozen"}
    space.cfg = cfg
    space.symbol = symbol
    space.groups = []
    space.base = space.spec("asm", space.ids, None)
    return space


def feedback(c):
    cfg = c["config"]
    records = []
    for symbol in c["queue"]:
        space = make_space(symbol, cfg)
        rows, stats = space.generate([], 0, 1, cfg["seed"], 4)
        for row in rows:
            row.update(proof=space.prove(row)[1], confirmed=True, cost=1,
                       gain=.05, ratios=[1.05], cycles=100, advance=True,
                       increment=.05, round=0)
        records.append(dict(symbol=symbol, rows=rows, stats=stats,
                            round=0, gain=.05, rate=1))
    return records


def test_prediction_does_not_commit_or_cross_sweep():
    c = setup()
    cfg, keys = c["config"], c["queue"]
    records = feedback(c)
    first, _ = schedule(cfg, keys, records, 0)
    assert first[2:] == (1, 2, 25)
    projected = list(pf.predict(cfg, keys, records, first, 10))
    assert [(task[0], task[2]) for task in projected] == [("b", 1), ("c", 1)]
    assert len(records) == 3
    assert not list(pf.predict(cfg, keys, [], schedule(cfg, keys, [], 0)[0], 3))
    assert schedule(cfg, keys, records, cfg["max_seconds"]) == (None, "time")
    for symbol, history, rnd, n, fast in [first, *projected]:
        task, _ = schedule(cfg, keys, records, 0)
        assert task == (symbol, history, rnd, n, fast)
        stamp = dict(ticket=pf.task_key(c, task), status="serial", effort=0)
        records.append(dict(symbol=symbol, round=rnd, rows=[{}], gain=0, rate=0,
                            stats=dict(fast=1, prefetch=stamp)))
    pf.audit(c, json.loads(json.dumps(records)))
    records[1]["rows"][0]["ratios"][0] += .01
    with pytest.raises(ValueError, match="quota"):
        pf.audit(c, records)


def test_guards_and_unused_budget_change_ticket():
    assert pf.round_width(context()["config"], 3) == 0
    for opts in (dict(round_prefetch_workers=True), dict(round_prefetch_workers=5),
                 dict(round_fast_cap=-1), dict(round_fast_cap=301)):
        with pytest.raises(ValueError):
            setup(**opts)
    for opts in (dict(hints=[1]), dict(references={"a": 1})):
        assert not pf.round_width(setup(**opts)["config"], 3)
    c = setup(round_fast_cap=0)
    cfg, keys = c["config"], c["queue"]
    records = feedback(c)
    task, _ = schedule(cfg, keys, records, 0)
    predicted, = pf.predict(cfg, keys, records, task, 1)
    records.append(dict(symbol=task[0], round=1, rows=[], gain=0, rate=0,
                        stats=dict(fast=1)))
    actual, _ = schedule(cfg, keys, records, 0)
    assert actual[:4] == predicted[:4] and actual[4] > predicted[4]
    assert pf.task_key(c, predicted) != pf.task_key(c, actual)
    assert pf.task_key(c, actual) != pf.task_key(setup(round_fast_cap=0, seed=7), actual)


def synthetic_producer(*args):
    from asm_opt_plugin import online_space
    online_space.Space = lambda plan, data, folder, symbol, model, cfg: make_space(symbol, cfg)
    pf.produce(*args)


def test_spawn_matches_serial_and_discards_history_drift(tmp_path, monkeypatch):
    from gpu_sim.api import model_id
    from S5_isaOpt.online import tools

    plan = tmp_path / "plan.json"
    pf.save(plan, {})
    c = setup()
    c.update(plan=pf.sha(plan), tools=tools(), model=model_id())
    cfg, keys = c["config"], c["queue"]
    records = feedback(c)
    first, _ = schedule(cfg, keys, records, 0)
    queue = pf.LaterRounds(tmp_path, plan, dict.fromkeys(keys), c)
    monkeypatch.setattr(pf, "produce", synthetic_producer)
    try:
        queue.fill(records, first)
        assert set(queue.pending) == {"b", "c"}
        b, other = pf.predict(cfg, keys, records, first, 2)
        symbol, history, rnd, n, fast = b
        serial = make_space(symbol, cfg)
        expected, stat = serial.generate(history, rnd, n, pf.seed(cfg, rnd), fast)
        target = make_space(symbol, cfg)
        got, status = queue.take(target, n, fast, rnd, history)
        assert status == "hit" and expected
        rows, stats, elapsed = got
        assert elapsed > 0 and stat["fast"] == stats["fast"]
        assert pf.digest(rows) == pf.digest(expected)
        for row in rows:
            assert target.prove(row) == serial.prove(row)
        symbol, history, rnd, n, fast = other
        history[0]["cycles"] += 1
        assert queue.take(make_space(symbol, cfg), n, fast, rnd, history) == (None, "changed")
    finally:
        queue.close()
    assert not queue.pending and not list(tmp_path.glob("proposal-*"))


@pytest.mark.parametrize("damage", ["proof", "quota", "model", "tools", "plan", "identity", "transient"])
def test_corrupt_or_stale_packet_cannot_change_live_space(tmp_path, monkeypatch, damage):
    from gpu_sim.api import model_id
    from S5_isaOpt import online

    plan = tmp_path / "plan.json"
    pf.save(plan, {})
    c = setup()
    monkeypatch.setattr(online, "tools", lambda: "tool")
    c.update(plan=pf.sha(plan), tools=online.tools(), model=model_id())
    cfg, keys = c["config"], c["queue"]
    task, _ = schedule(cfg, keys, feedback(c), 0)
    symbol, hist, rnd, n, fast = task
    live = make_space(symbol, cfg)
    worker = make_space(symbol, cfg)
    rows, stats = worker.generate(hist, rnd, n, pf.seed(cfg, rnd), fast)
    stamp = pf.task_key(c, task)
    path = tmp_path / ("proposal-" + stamp + ".json")
    packet = dict(ticket=stamp, identity=pf.identity(worker),
                  rows=rows, stats=stats, duration=.1, finished=pf.monotonic())
    if damage == "proof":
        rows[-1]["proof"] = {"unsafe": True}
    elif damage == "quota":
        stats["fast"] += fast
    elif damage == "model":
        monkeypatch.setattr("gpu_sim.api.model_id", lambda: "other")
    elif damage == "tools":
        monkeypatch.setattr(online, "tools", lambda: "other")
    elif damage == "plan":
        pf.save(plan, {"changed": True})
    elif damage == "identity":
        live.mapped.base.cand["plan_sha256"] = "other"
    pf.save(path, packet)

    class Finished:
        exitcode = 0

        def join(self, *args):
            pass

        def is_alive(self):
            return False

        def close(self):
            pass

    queue = pf.LaterRounds(tmp_path, plan, dict.fromkeys(keys), c)
    queue.pending[symbol] = path, Finished(), pf.monotonic() + 5
    if damage == "transient":
        root = tmp_path / "gfx/kernel_gen/gemm"
        template = root / "S3_asm/templates/file.inc"
        template.parent.mkdir(parents=True)
        template.write_text("old")
        with pytest.raises(pf.source_guard.SourceDrift):
            with pf.source_guard.observe(root):
                template.write_text("changed")
                template.write_text("old")
                queue.take(live, n, fast, rnd, hist)
                pytest.fail("stale worker was accepted or silently discarded")
    else:
        value, status = queue.take(live, n, fast, rnd, hist)
        assert value is None and status in {"discarded", "changed"}
    assert not live.controls and not queue.pending and not path.exists()


def test_trace_speculation_is_causal_and_replayable(tmp_path, monkeypatch):
    from gpu_sim.api import model_id
    from S5_isaOpt.online import tools
    from S5_isaOpt.trace_policy import bind, validate
    from S5_isaOpt.test.test_trace_policy import P

    plan = tmp_path / "plan.json"
    pf.save(plan, {})
    c = setup(trace_policy=dict(P, improvement=.2), prefetch_workers=2)
    c.update(plan=pf.sha(plan), tools=tools(), model=model_id())
    cfg, keys = c["config"], c["queue"]
    validate(cfg)
    assert not pf.width(cfg, len(keys))
    records = feedback(c)
    first, _ = schedule(cfg, keys, records, 0)
    queue = pf.LaterRounds(tmp_path, plan, dict.fromkeys(keys), c)
    monkeypatch.setattr(pf, "produce", synthetic_producer)
    try:
        queue.fill(records, first)
        assert not queue.pending  # Still needs a device capture.
        evidence = dict(round=0, parent="base", hints=[], receipt="original")
        for rec in records:
            rec["stats"]["capture"] = evidence
        queue.fill(records, first)
        assert set(queue.pending) == {"b", "c"}
        b, other = pf.predict(cfg, keys, records, first, 2)
        symbol, history, rnd, n, fast = b
        target = make_space(symbol, cfg)
        bind(target, history, evidence)
        serial = make_space(symbol, cfg)
        bind(serial, history, evidence)
        expected, stats = serial.generate(history, rnd, n, pf.seed(cfg, rnd), fast)
        got, status = queue.take(target, n, fast, rnd, history)
        assert status == "hit" and pf.digest(got[0]) == pf.digest(expected)
        assert stats["trace"] == got[1]["trace"]
        assert stats["trace"]["receipt"] == pf.digest(evidence)
        symbol, history, rnd, n, fast = other
        stale = make_space(symbol, cfg)
        bind(stale, history, dict(evidence, receipt="changed"))
        assert queue.take(stale, n, fast, rnd, history) == (None, "changed")
    finally:
        queue.close()
