"""Periodic macro-resource reservations must replay independently."""

from copy import deepcopy
import pytest
from scheduler.service_schedule import construct, verify
from scheduler.model import Node


def groups():
    return [
        Node(("load", 1, 0), "global_load", 1, {}, 1, 2, 0, {"发射": 1, "memory": 2}),
        Node(("read", 0, 0), "ds_read", 1, {}, 1, 2, 0, {"发射": 1, "memory": 2}),
        Node(
            ("acc", 0, 0),
            "wmma",
            1,
            {("load", 0, 0): False, ("read", 0, 0): False},
            8,
            8,
            0,
            {"发射": 1, "计算": 8},
        ),
    ]


def test_joint_capacity_replay():
    group = groups()
    plan = construct(group, 1, 12)
    assert plan["status"] == "constructed"
    verify(group, 1, 12, plan)
    for change in ("overlap", "period", "missing", "wrap", "nan", "timestamp"):
        altered = deepcopy(plan)
        service = altered["services"]
        if change == "period":
            altered["period"] = 13
        elif change == "overlap":
            service[0]["memory"] = service[1]["memory"]
        elif change == "missing":
            del service[0]["memory"]
        elif change == "wrap":
            service[0]["memory"] = 11.5
        elif change == "nan":
            service[0]["memory"] = float("nan")
        else:
            altered["starts"][-1] = 0
        with pytest.raises(ValueError):
            verify(group, 1, 12, altered)


def test_unresolved_is_not_a_score():
    group = groups()
    assert construct(group, 1, 8)["status"] == "unresolved"
    group[0].costs["memory"] = 11
    assert construct(group, 1, 12)["status"] == "unresolved"


def test_services_may_queue_across_period_boundary():
    # Two requests released after an eight-cycle operation in a ten-cycle
    # period. The second has to start service in the following period.
    a = ("acc", 0, 0)
    group = [
        Node(a, "wmma", 1, {}, 8, 8, 8, {"计算": 8}),
        Node(("a", 1, 0), "global_load", 1, {a: False}, 1, 3, 0, {"bus": 3, "发射": 1}),
        Node(("b", 1, 0), "global_load", 1, {a: False}, 1, 3, 0, {"bus": 3, "发射": 1}),
        Node(
            ("consume", 0, 0),
            "wait_vmem",
            0,
            {("a", 0, 0): False, ("b", 0, 0): False},
            0,
            0,
            0,
            {},
        ),
    ]
    result = construct(group, 1, 10)
    assert result["status"] == "constructed"
    assert max(s.get("bus", 0) for s in result["services"]) > 10
    verify(group, 1, 10, result)
    result["starts"][-1] = 0
    with pytest.raises(ValueError):
        verify(group, 1, 10, result)


def test_ordered_channel_can_reject_an_optimistic_witness():
    group = groups()
    plan = construct(group, 1, 12)
    assert plan["status"] == "constructed"
    # Independent transfer intervals may be completed out of issue order.
    early, late = sorted(range(2), key=plan["starts"].__getitem__)
    for i, start in ((early, 0), (late, 1)):
        plan["starts"][i] = start
        plan["services"][i]["发射"] = start
    plan["services"][late]["memory"] = 1
    plan["services"][early]["memory"] = 3
    plan["period"] = 14
    plan["starts"][2] = 6
    plan["services"][2] = {"发射": 6, "计算": 6}
    verify(group, 1, 14, plan)
    with pytest.raises(ValueError):
        verify(group, 1, 14, plan, ordered=True)
    ordered = construct(group, 1, 14, ordered=True)
    assert ordered["status"] == "constructed"
    verify(group, 1, 14, ordered, ordered=True)


def test_barrier_blocks_issue_and_wait_can_close_period():
    from scheduler.service_schedule import reserve_controls, graph

    acc, wait, read, bar = (
        ("math", 0, 0),
        ("ready", 0, 0),
        ("fragment", 1, 0),
        ("publish", 0, 0),
    )
    group = [
        Node(acc, "wmma", 1, {wait: False}, 12, 12, 0, {"发射": 1, "计算": 12}),
        Node(read, "ds_read", 1, {}, 1, 3, 0, {"发射": 1, "memory": 2}),
        Node(wait, "wait_lds", 0, {("fragment", 0, 0): False}, 0, 0, 0, {}),
        Node(bar, "barrier", 1, {read: False}, 4, 4, 0, {"发射": 1, "同步": 4}),
    ]
    timed = reserve_controls(group, 1, 1)
    assert timed[3].costs["发射"] == 4
    assert timed[2].key == ("ready", 1, 0)
    assert timed[2].after == {read: False}
    assert sum(d for u, v, lag, d in graph(timed, 1)) == 1
    assert timed[0].after == group[0].after
    assert group[2].span == 0 and group[3].costs["发射"] == 1
    plan = construct(timed, 1, 12, ordered=True)
    assert plan["status"] == "constructed"
    verify(timed, 1, 12, plan, ordered=True)
    plan["services"][2].clear()
    with pytest.raises(ValueError):
        verify(timed, 1, 12, plan, ordered=True)


def test_same_period_source_cannot_move_wait_earlier():
    from scheduler.service_schedule import reserve_controls

    a, b, c = groups()
    wait = Node(("ready", 0, 0), "wait_vmem", 0, {b.key: False}, 0, 0, 0, {})
    c.after = {wait.key: False}
    timed = reserve_controls([a, b, wait, c], 1, 2)
    assert timed[2].key == wait.key
    assert timed[2].ready == 2


@pytest.mark.parametrize(
    "period,span,requests",
    [
        (12, 6, [(5, 4, 4, 2), (11, 4, 5, 2)]),
        (15, 11, [(7, 3, 2, 3), (12, 4, 5, 4)]),
    ],
)
def test_calendar_backtracking(period, span, requests):
    group = [
        Node(
            (str(j), 0, 0),
            "global_load",
            1,
            {},
            issue,
            ready,
            0,
            {"发射": issue, "x": x, "y": y},
        )
        for j, (ready, issue, x, y) in enumerate(requests)
    ]
    inputs = {(str(j), -1, 0): False for j in range(len(requests))}
    group.append(
        Node(("acc", 0, 0), "fma", 1, inputs, span, span, 0, {"发射": 1, "计算": span})
    )
    plan = construct(group, 1, period, ordered=True)
    assert plan["status"] == "constructed"
    verify(group, 1, period, plan, ordered=True)
