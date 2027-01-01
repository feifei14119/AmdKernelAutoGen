"""The aggregate issue lane alone can hide a collision inside a math group."""

import pytest
from scheduler.cadence import conflicts
from scheduler.model import Node
from scheduler.retiming import retime
from scheduler.service_schedule import verify


def case(width=3):
    group = [
        Node(("product", 0, 0), "wmma", 4, {}, 32, 32, 1, {"发射": 4, "计算": 32}),
        Node(("address", 0, 0), "address_setup", 4, {}, 4, 4, 0, {"发射": 4}),
        Node(
            ("sync", 0, 0),
            "barrier",
            1,
            {},
            width,
            width,
            0,
            {"发射": width, "同步": width},
        ),
    ]
    starts = [0, 4, 8]
    plan = dict(
        period=32,
        starts=starts,
        keys=[list(x.key) for x in group],
        services=[dict.fromkeys(x.costs, t) for x, t in zip(group, starts)],
    )
    verify(group, 1, 32, plan, ordered=True)
    return group, plan


def test_shift_issue_after_interior_reservation():
    group, plan = case()
    assert list(conflicts(group, plan["starts"])) == [(0, 2, 9, 0)]
    assert retime(group, 1, plan)["starts"] == [0, 4, 8]
    solved = retime(group, 1, plan, cadence=True)
    assert solved["starts"] == [0, 1, 5]
    assert not list(conflicts(group, solved["starts"]))


@pytest.mark.parametrize(
    "offset,hit",
    [(9, False), (13, False), (13.2, True), (15.9, True), (17, False), (24, True)],
)
def test_contact_boundaries(offset, hit):
    group, _ = case()
    assert bool(list(conflicts(group, [0, 4, offset]))) == hit


def test_contiguous_operation_cannot_fit():
    group, plan = case(8)
    assert retime(group, 1, plan, cadence=True)["status"] == "unresolved"


def test_replay_counts_spaced_reservations_once():
    group, plan = case(4)
    with pytest.raises(ValueError):
        verify(group, 1, 32, plan, ordered=True, spaced_math=True)
    solved = retime(group, 1, plan, cadence=True)
    assert solved["starts"] == [0, 1, 9]
    verify(group, 1, 32, solved, ordered=True, spaced_math=True)
