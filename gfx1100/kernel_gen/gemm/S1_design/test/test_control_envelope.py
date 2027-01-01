"""Aggregate throughput can hide a missed scalar issue deadline."""

import pytest
from scheduler.control_envelope import (
    ADDRESS,
    ADVANCE,
    augment,
    LOOP_EXIT,
    GUARDED_ADDRESS,
)
from scheduler.model import Node
from scheduler.service_schedule import construct, graph, verify


def build(items, unit=1, slots=1):
    steps = [dict(id=n.key, operand=side) for n, side in items]
    ir = dict(phases=dict(coreloop=steps), tiles_per_round=unit)
    return augment(ir, [n for n, _ in items], slots)


def math(q, span):
    return Node(("acc", q, 0), "wmma", 2, {}, span, span, 1, {"计算": span, "发射": 2})


def test_exit_uses_last_issue_not_completion():
    # One shared issue slot per WMMA, a six-slot update and backedge.
    for span, expected in [(12, "unresolved"), (14, "constructed")]:
        group = build([(math(0, span), None)])
        plan = construct(group, 1, span, ordered=True)
        assert plan["status"] == expected
        if expected == "constructed":
            assert plan["starts"] == [0, span - LOOP_EXIT]
            plan["starts"][-1] -= 1
            plan["services"][-1]["发射"] -= 1
            with pytest.raises(ValueError):
                verify(group, 1, span, plan, ordered=True)


def test_every_tile_has_a_tail_and_phase_fence():
    g = build([(math(0, 16), None), (math(1, 16), None)], 2)
    assert g[0].after == {(ADVANCE, -1, 0): True}
    assert g[2].after == {(ADVANCE, 0, 0): True}
    assert [x.op for x in g].count(ADVANCE) == 2
    assert construct(g, 2, 32, ordered=True)["status"] == "constructed"
    with pytest.raises(ValueError):
        build([(math(0, 16), None), (math(2, 16), None)], 2)


def test_dynamic_pointer_released_at_issue_and_kept_across_same_base():
    def load(side, q, j):
        return (
            Node(
                ("load_" + side, q, j),
                "global_load",
                1,
                {},
                1,
                250,
                250,
                {"发射": 1, "L2": 50},
            ),
            side,
        )

    g = build(
        [
            load("A", 1, 0),
            load("A", 1, 1),
            load("B", 1, 0),
            load("B", 2, 1),
            (math(0, 128), None),
        ],
        slots=2,
    )
    setups = [n for n in g if n.op == ADDRESS]
    assert len(setups) == 3 and all(n.span == 2 * GUARDED_ADDRESS for n in setups)
    assert g[1].after == g[2].after
    assert all(g[i].key in setups[1].after for i in [1, 2])
    assert all(
        lag == 1
        for u, v, lag, d in graph(g, 1)
        if g[u].op == "global_load" and g[v].op == ADDRESS
    )


def test_control_front_uses_fixed_witness_even_if_other_solver_missed():
    from scheduler.locality import frontier

    def row(i, nominal, stress, status):
        return dict(
            id=i,
            rank=i,
            waves=4,
            ranks=dict(nominal=1),
            control_calendar=dict(status=status),
            bound=dict(transfer_pressure=nominal),
            separate_both=dict(pressure=stress, service=dict(status="unresolved")),
        )

    rows = [
        row(1, 0.3, 0.5, "unresolved"),
        row(2, 0.4, 0.7, "constructed"),
        row(3, 0.5, 0.6, "constructed"),
        row(4, 0.6, 0.7, "constructed"),
    ]
    assert [r["id"] for r in frontier(rows, "separate_both", controlled=True)] == [2, 3]


def test_base_order_is_local_and_requires_last_use_of_every_request():
    from scheduler.control_envelope import leases, BY_USE, REFERENCE
    from types import SimpleNamespace

    def request(side, q, k):
        return SimpleNamespace(op="global_load", key=(side, q, k)), side

    ops = [
        request("A", 3, 0),
        request("B", 1, 1),
        request("B", 1, 2),
        request("A", 1, 0),
    ]
    own, ref = leases(ops, REFERENCE)
    reordered, deps = leases(ops, BY_USE)
    assert own == reordered
    assert ref[1] == {} and deps[3] == {}
    assert deps[1] == {("B", 1, 1): True, ("B", 1, 2): True}
    assert deps[2] == {("A", 1, 0): True}
    with pytest.raises(ValueError):
        leases(ops, "unknown")


def test_ties_reverse_only_within_a_target():
    from scheduler.control_envelope import leases, REVERSE_TIES
    from types import SimpleNamespace

    ops = [
        (SimpleNamespace(op="global_load", key=(x, q, 0)), x)
        for x, q in (("B", 2), ("A", 1), ("B", 1))
    ]
    _, deps = leases(ops, REVERSE_TIES)
    assert deps == {3: {}, 2: {("B", 1, 0): True}, 1: {("A", 1, 0): True}}


def test_nominal_replay_cannot_be_upgraded_to_all_cases(monkeypatch):
    from scheduler import control_envelope as controls
    from scheduler.service_schedule import construct

    group = [math(0, 14)]
    plan = dict(construct(group, 1, 14, ordered=True), policy=controls.POLICY)

    def fake_control(ir, p, hw, order):
        return (
            [math(0, 16)] if hw.get("share_panels_within_sa") is False else group
        ), 1

    monkeypatch.setattr(controls, "controlled", fake_control)
    controls.replay(dict(tiles_per_round=1), None, {}, 14, plan, nominal=True)
    with pytest.raises(ValueError):
        controls.replay(dict(tiles_per_round=1), None, {}, 14, plan)


def test_nominal_control_is_bound_to_service_digest():
    from scheduler.locality import evidence_digest

    assert evidence_digest("same", {}) != evidence_digest(
        "same", dict(nominal_control={})
    )
