"""Synthetic controls, arbitrary names, work scales and drift directions."""
from copy import deepcopy
import json

import pytest

from asm_opt.micro.feedback import absolute_priority, relative
from asm_opt.micro.lineages import parent_priority, exploration_peer
from asm_opt.online import nominees
from S5_isaOpt import workpoint as wp, prefetch


def samples(rate, period):
    return [dict(seed=i, offset=i+1, p50=period, point=dict(effective_mhz=rate, khz=100000))
            for i in range(4)]


CFG = dict(feedback_protocol=wp.FEEDBACK, strategy="full", panel_diversity=True, top=2,
           seed=17, search_protocol=wp.SHORT_SEARCH)


def fixture(symbol="space", freq=10, scale=1):
    def row(name, rnd, cost, advance=False):
        return dict(id=symbol+name, round=rnd, cycles=scale*cost, confirmed=True,
                    confirm=samples(freq*(rnd+1), scale*cost), advance=advance,
                    origin="ordinary", ratios=[100/cost]*4)

    return [dict(symbol=symbol, round=0, incumbent="baseline", base=dict(id="baseline"),
                 asm_confirm=samples(freq, 100*scale), incumbent_confirm=samples(freq, 100*scale),
                 rows=[row("a", 0, 50, True), row("b", 0, 70)]),
            dict(symbol=symbol, round=1, incumbent=symbol+"a",
                 asm_confirm=samples(freq*2, 100*scale), incumbent_confirm=samples(freq*2, 90*scale),
                 rows=[row("c", 1, 60, True), row("d", 1, 65)])]


@pytest.mark.parametrize("name,freq,scale", [("q", 10, 1), ("arbitrary", 123, 7)])
def test_history_replay_and_ranking(name, freq, scale):
    states = fixture(name, freq, scale)
    original = deepcopy(states)
    hist = wp.final_history({}, states, name)
    view = wp.final_history(CFG, states, name)
    a, b, c, d = view
    assert states == original
    assert [r["id"] for r in hist] == [r["id"] for r in view]
    assert absolute_priority(a) == (False, scale*90)
    assert relative(a) == pytest.approx(100/90-1)
    assert sorted(view, key=parent_priority(view)) == [c, d, a, b]
    assert exploration_peer(c, [a, b, d]) is d
    assert nominees(hist, CFG)[0] is hist[0]
    assert nominees(view, CFG) == [c, d]
    task = (name, hist, 2, 10, 40)
    future = dict(states[0], round=2)
    projected = wp.feedback_task(CFG, [*states, future, *fixture("other")], task)
    assert projected[1] == view
    context = dict(config=CFG)
    replay = wp.feedback_task(CFG, json.loads(json.dumps(states)), task)
    assert prefetch.task_key(context, projected) == prefetch.task_key(context, replay)
    assert prefetch.task_key(context, task) != prefetch.task_key(context, projected)


def test_control_and_legacy_guards():
    states = fixture()
    hist = wp.final_history({}, states, "space")
    task = ("space", hist, 2, 10, 40)
    assert wp.feedback_task({}, states, task) is task
    with pytest.raises(ValueError, match="protocol"):
        wp.feedback_task(dict(CFG, feedback_protocol="future"), states, task)
    for group in (samples(10, 100), samples(10, 100)[:2]+samples(20, 100)[2:]):
        states[1]["incumbent_confirm"] = group
        assert wp.feedback_task(CFG, states, task)[1] is hist
    states[1]["incumbent_confirm"] = [dict(p50=20)]
    assert wp.feedback_task(CFG, states, task)[1] is hist


def test_invalid_rebinding():
    states = fixture()
    states[1]["incumbent_confirm"][0]["offset"] += 1
    with pytest.raises(ValueError, match="unpaired"):
        wp.final_history(CFG, states, "space")
    states[1]["incumbent"] = "wrong"
    with pytest.raises(ValueError, match="parent"):
        wp.final_history(CFG, states, "space")


def test_reverse_drift_and_unstable_anchor():
    states = fixture()
    for state in states:
        for group in [state["asm_confirm"], state["incumbent_confirm"],
                      *(r["confirm"] for r in state["rows"])]:
            for s in group:
                s["point"]["effective_mhz"] = 100 / s["point"]["effective_mhz"]
    assert absolute_priority(wp.final_history(CFG, states, "space")[0]) == (False, 90)
    states[1]["incumbent_confirm"][0]["point"]["effective_mhz"] *= 2
    assert wp.final_history(CFG, states, "space") == wp.final_history({}, states, "space")


def test_version_and_forged_view():
    with pytest.raises(ValueError, match="protocol"):
        wp.verify_search({}, dict(CFG, feedback_protocol="future"))
    with pytest.raises(ValueError, match="override"):
        wp.verify_search(dict(rows=[dict(_feedback={})]), CFG)


def test_prefetch_replays_prefix_and_rejects_stale_ticket():
    from asm_opt.online import schedule
    from S5_isaOpt.test.test_round_prefetch import setup

    ctx = setup(feedback_protocol=wp.FEEDBACK, search_protocol=wp.SHORT_SEARCH,
                batches=[2, 2, 2], race_after=0)
    cfg, keys = ctx["config"], ctx["queue"]
    records = []
    for name in keys:
        records.append(dict(fixture(name)[0], stats=dict(fast=2), gain=.1, rate=1))
    for name in keys:
        task, _ = schedule(cfg, keys, records, 0)
        assert task[0] == name
        stamp = dict(ticket=prefetch.task_key(ctx, task), status="serial", effort=0)
        records.append(dict(fixture(name)[1], stats=dict(fast=1, prefetch=stamp), gain=.1, rate=1))
    first, _ = schedule(cfg, keys, records, 0)
    forecasts = list(prefetch.predict(cfg, keys, records, first, len(keys)-1))
    assert forecasts
    for name in keys:
        task, _ = schedule(cfg, keys, records, 0)
        projected = wp.feedback_task(cfg, records, task)
        assert projected[0] == name and projected[1][0]["_feedback"]["cycles"] == 90
        if name != first[0]:
            assert projected[1] == forecasts.pop(0)[1]
        stamp = dict(ticket=prefetch.task_key(ctx, projected), status="serial", effort=0)
        records.append(dict(symbol=name, round=2, stats=dict(fast=1, prefetch=stamp),
                            gain=0, rate=1, rows=[]))
    prefetch.audit(ctx, json.loads(json.dumps(records)))
    records[-1]["stats"]["prefetch"]["ticket"] = prefetch.task_key(ctx, task)
    with pytest.raises(ValueError, match="quota"):
        prefetch.audit(ctx, records)
