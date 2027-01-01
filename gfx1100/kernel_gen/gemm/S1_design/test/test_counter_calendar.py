"""A wait covers a periodic prefix, not just its named request."""

from dataclasses import replace
import pytest
from scheduler.counter_calendar import check, events, strengthen
from scheduler.model import Node


def node(name, op, ready=1, after=()):
    return Node(
        (name, 0, 0), op, 1, dict.fromkeys(after, False), 1, ready, 0, {"发射": 1}
    )


def sample():
    a = node("old", "global_load", 8)
    b = node("young", "global_load", 1)
    w = node("wait", "wait_vmem", after=[b.key])
    plan = dict(starts=[0, 1, 3], period=10, services=[{}, {}, {}])
    return [a, b, w], plan


def test_older_unfinished_request_blocks_named_younger_prefix():
    g, p = sample()
    r = check(g, 1, p, [], 1, "vmem")
    assert r == dict(waits=1, prefix_conflicts=1, drain_conflicts=1, grouped_suffix=2)
    p["starts"][-1] = 8
    assert check(g, 1, p, [], 1, "vmem")["prefix_conflicts"] == 0


def test_suffix_reuses_the_previous_period_and_keeps_explicit_drain():
    g, p = sample()
    g[0].ready = 1
    g[1].ready = 7
    g[-1].after = {g[0].key: False}
    r = check(g, 1, p, [], 1, "vmem")
    assert (r["prefix_conflicts"], r["drain_conflicts"], r["grouped_suffix"]) == (
        0,
        1,
        1,
    )
    assert (
        check(g, 1, p, [dict(id=("wait", 1, 0), max_outstanding=0)], 1, "vmem")[
            "prefix_conflicts"
        ]
        == 1
    )
    g[1].ready = 27
    g[-1].after = {("young", -3, 0): False}
    r = check(g, 1, p, [], 1, "vmem")
    assert r["grouped_suffix"] == 5 and not r["prefix_conflicts"]


def test_periodic_wait_coverage_spans_seam_and_never_skips_mandatory_drain():
    req = node("req", "ds_read")
    first = node("first", "wait_lds", after=[("req", -1, 0)])
    last = node("last", "wait_lds", after=[req.key])
    g = [first, req, last]
    p = dict(starts=[0, 2, 5], period=8)
    m, skip = strengthen(g, 1, [], p, "covered")
    assert skip == {0} and ("last", -1, 0) in m[0].after
    assert ("last", -1, 0) in m[1].after
    assert g[0].after == {("req", -1, 0): False}
    m, skip = strengthen(g, 1, [dict(id=first.key, max_outstanding=0)], p, "covered")
    assert not skip and first.key in m[1].after
    with pytest.raises(ValueError):
        strengthen(g, 1, [], p, "unverified")


def test_reject_unknown_or_future_request():
    g, p = sample()
    for target in [("young", 1, 0), ("bad", 0, 0)]:
        g[-1].after = {target: False}
        with pytest.raises(ValueError):
            events(g, 1, p, [], "vmem")


def test_group_queued_service_end_and_multiplicity():
    g, p = sample()
    g[0] = replace(g[0], ready=1, count=4, costs={"L2": 2})
    g[1].count = 2
    p["services"][0] = {"L2": 2}
    r = check(g, 1, p, [], 2, "vmem")
    assert r["prefix_conflicts"] == 1 and r["grouped_suffix"] == 3


def test_replay_recomputes_metrics_and_checks_secondary_start_times(monkeypatch):
    from copy import deepcopy
    from scheduler import counter_calendar as cc
    from scheduler.service_schedule import construct

    math = Node(("acc", 0, 0), "wmma", 1, {}, 8, 8, 1, {"发射": 1, "计算": 8})
    request = node("read", "ds_read", 3)
    wait = node("done", "wait_lds", after=[request.key])
    g = [math, request, wait]
    p = construct(g, 1, 12, ordered=True)
    assert p["status"] == "constructed"
    ir = dict(tiles_per_round=1, phases=dict(coreloop=[]))
    monkeypatch.setattr(cc, "source", lambda *args: (g, 1))
    result = cc.audit(ir, None, {}, p)
    assert result["method"] == "fixed"
    for field in ("original", "final"):
        bad = deepcopy(result)
        bad[field]["lds"]["waits"] += 1
        with pytest.raises(ValueError):
            cc.replay(ir, None, {}, p, bad)
    bad = dict(result, method="repacked", schedule=deepcopy(p))
    bad["schedule"]["starts"][-1] = bad["schedule"]["starts"][1]
    with pytest.raises(ValueError):
        cc.replay(ir, None, {}, p, bad)


def test_issued_endpoint_covers_all_prior_requests_without_requiring_future_ones():
    reqs = [node(str(j), "ds_read") for j in range(5)]
    w = node("needed", "wait_lds", after=[reqs[0].key])
    group = reqs + [w]
    plan = dict(starts=[0, 1, 2, 3, 6, 5], period=9)
    mod, skipped = strengthen(group, 1, [], plan, "issued")
    assert not skipped
    assert all(x.key in mod[5].after for x in group[:4])
    assert group[4].key not in mod[5].after and w.key in mod[4].after


def test_retime_preserves_orders_and_waits_for_unnamed_older_requests():
    from scheduler.retiming import lane_order, retime

    g, plan = sample()
    plan["services"] = [{"发射": t} for t in plan["starts"]]
    steps = [dict(id=x.key, op=x.op) for x in g]
    mod, skipped = strengthen(g, 1, steps, plan, "retimed")
    assert not skipped and g[0].key in mod[-1].after
    assert g[0].key not in g[-1].after
    result = retime(mod, 1, plan)
    assert result["status"] == "constructed" and result["starts"][-1] == 8
    assert lane_order(plan) == lane_order(result)
    assert retime(mod, 1, dict(plan, period=8))["status"] == "unresolved"
