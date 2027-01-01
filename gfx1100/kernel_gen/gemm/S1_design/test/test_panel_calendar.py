"""Admission, conservation and release across a split periodic panel."""

from copy import deepcopy

import pytest

from scheduler.model import Node
from scheduler.panel_calendar import expand, POLICIES
from scheduler.service_schedule import graph, construct, verify


def panel(waves, slices=6, packs=9, op="ds_write"):
    slots = (waves + 3) // 4
    n = packs * slots
    key = ("panel", 2, 0)
    step = dict(
        op=op,
        id=list(key),
        access=dict(
            scope="tg",
            k_elements=slices * 16,
            width_B=16,
            payload_B=waves * 32 * 16 * packs,
        ),
    )
    ir = dict(
        tiles_per_round=2, sub_k=16, waves_per_tg=waves, phases=dict(coreloop=[step])
    )
    ops = [
        Node(key, op, n, {}, n, n + 9, 10, {"memory": n / 2, "发射": n}),
        Node(
            ("ready", 0, 0),
            "wait_lds",
            0,
            {("panel", 0, 0): False},
            1,
            1,
            0,
            {"发射": 1},
        ),
        Node(
            ("acc", 0, 0),
            "wmma",
            1,
            {("ready", 0, 0): False},
            8,
            8,
            5,
            {"计算": 8, "发射": 1},
        ),
    ]
    return ir, ops, slots


@pytest.mark.parametrize("waves", [4, 8, 12])
@pytest.mark.parametrize("op", ["global_load", "ds_write"])
def test_whole_packs_conserve_every_channel_and_wrap(waves, op):
    ir, original, slots = panel(waves, op=op)
    ops = expand(ir, original, slots, "whole-pack-transfers-v1")
    assert [x.count for x in ops[:-2]] == [3 * slots] * 3
    for k, v in original[0].costs.items():
        assert sum(x.costs[k] for x in ops[:-2]) == v
    assert all(x.ready == 3 * slots + 9 for x in ops[:-2])
    edges = list(graph(ops, 2))
    assert all((i, 3, ops[i].ready, 1) in edges for i in range(3))
    assert all((i, i + 1, ops[i].span, 0) in edges for i in range(2))
    proof = construct(ops, 2, 128, ordered=True)
    assert proof["status"] == "constructed"
    verify(ops, 2, 128, proof, ordered=True)
    broken = deepcopy(proof)
    broken["keys"].pop()
    with pytest.raises(ValueError):
        verify(ops, 2, 128, broken, ordered=True)
    with pytest.raises(ValueError):
        verify(original, 2, 128, proof, ordered=True)


def test_panel_group_eligibility():
    ir, ops, slots = panel(4, op="global_load")
    assert expand(ir, ops, slots, "whole-pack-writes-v1") is None
    with pytest.raises(ValueError):
        expand(ir, ops, slots, "arbitrary")
    for field, value in [
        ("scope", "wave"),
        ("payload_B", 4097),
        ("k_elements", 16),
        ("k_elements", 47),
        ("payload_B", 3072),
    ]:
        altered = deepcopy(ir)
        altered["phases"]["coreloop"][0]["access"][field] = value
        for policy in POLICIES:
            assert expand(altered, ops, slots, policy) is None


@pytest.mark.parametrize("waves", [4, 8, 12])
@pytest.mark.parametrize(
    "packs,slices,mode,parts",
    [
        (9, 4, "bounded-factor", 3),
        (15, 8, "bounded-factor", 5),
        (7, 4, "single-pack", 7),
        (6, 4, "bounded-factor", 3),
    ],
)
def test_integral_non_slice_groups(waves, packs, slices, mode, parts):
    ir, ops, slots = panel(waves, slices, packs)
    changed = expand(ir, ops, slots, f"{mode}-writes-v1")
    assert len(changed) == parts + 2
    assert all(x.count == packs // parts * slots for x in changed[:-2])
    for k, v in ops[0].costs.items():
        assert sum(x.costs[k] for x in changed[:-2]) == pytest.approx(v)
    assert len(changed[-2].after) == parts


def test_coprime_panel_fills_discontinuous_issue_windows():
    from scheduler.service_schedule import panel_retry

    ir, ops, slots = panel(4, 4, 9)
    group = ops[:1] + [
        Node(("compute", 0, k), "wmma", 1, {}, 6, 6, 4, {"计算": 6, "发射": 1})
        for k in range(4)
    ]
    assert expand(ir, group, slots, "whole-pack-writes-v1") is None
    assert construct(group, 2, 24, ordered=True)["status"] == "unresolved"
    proof, shaped = panel_retry(ir, group, 24, slots, True)
    assert proof["panel_policy"] == "bounded-factor-writes-v1"
    verify(shaped, 2, 24, proof, ordered=True)


@pytest.mark.parametrize("policy", POLICIES)
def test_preserve_parent_and_release_of_old_panel(policy):
    ir, group, slots = panel(8, slices=4, packs=6)
    original = group[0]
    original.after[("reader", 1, 0)] = True
    group[1].after[("panel", 0, 0)] = True
    changed = expand(ir, group, slots, policy)
    assert changed
    for x in changed[:-2]:
        assert x.after[("reader", 1, 0)] is True
        assert changed[-2].after[(x.key[0], 0, 0)] is True
    assert len(changed[-2].after) == len(changed) - 2


@pytest.mark.parametrize("policy", POLICIES)
def test_no_split_partial_or_inconsistent_count(policy):
    ir, ops, slots = panel(4, slices=4, packs=6)
    for field in ("count", "span"):
        altered = deepcopy(ops)
        setattr(altered[0], field, ops[0].count + 1)
        assert expand(ir, altered, slots, policy) is None
    ir["phases"]["coreloop"][0]["access"]["payload_B"] -= 16
    assert expand(ir, ops, slots, policy) is None


def test_old_partition_does_not_split_coprime_panels_on_replay():
    ir, ops, slots = panel(4, slices=5, packs=9)
    for target in ("writes", "transfers"):
        assert expand(ir, ops, slots, f"whole-pack-{target}-v1") is None
        assert expand(ir, ops, slots, f"bounded-factor-{target}-v1")


def test_service_success_is_not_the_last_counter_attempt():
    from scheduler.service_schedule import panel_options, panel_retry

    ir, ops, slots = panel(4, 4, 9)
    group = ops[:1]
    first, original = panel_retry(ir, group, 48, slots, True)
    assert first["status"] == "constructed" and original is group
    options = list(panel_options(ir, group, 48, slots, True))
    assert options[0] == (first, original)
    assert [len(nodes) for _, nodes in options] == [1, 3, 9]
    for proof, shaped in options:
        verify(shaped, 2, 48, proof, ordered=True)
