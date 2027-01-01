"""Independent allocation, dependency and tail checks for shared fragment slots."""

import json
from copy import deepcopy
from dataclasses import replace
from itertools import product

import pytest

from gemm_pipeline import lower_pipeline, analyze_resources
from gemm_types import Problem, Tile
from hardware import load_profile
from scheduler.graph import Graph, Structure
from scheduler.lifetimes import analyze
from scheduler.pools import Pool, options
from scheduler.program import validate_rotation
from scheduler.selection import rotation_period
from scheduler.synthesis import grouping, uniform_product, allocation_period
from scheduler.verifier import verify
from scheduler.pressure_floor import diagnose


def problem(axis=0, bk=16, batch=1, prefetch=2, slots=2, path=None):
    m, n = (4, 2) if not axis else (2, 4)
    side = "AB"[axis]
    path = path or side
    p = Problem(16 * m * 12, 16 * n * 16, 7 * bk, "fp16", "rcr", (0, 0, 0))
    t = Tile(2, 2, m, n, bk, True, 0, False, prefetch, 0, slots, batch, 1)
    base = uniform_product(t, Structure(path, max(1, prefetch), 1, 1))
    cells = grouping(m, n, 1, axis, "stripe")
    spec = replace(base, cells=cells)
    return p, t, spec


def lower(p, t, s):
    g = Graph(p, t, s)
    ir = lower_pipeline(p, t, t.vgpr_buffers, graph=g, order=g.reference())
    verify(ir)
    validate_rotation(ir)
    analyze_resources(ir, load_profile(None))
    analyze(ir, 256)
    return ir


def test_slot_owner_matches_explicit_stream():
    for length in range(2, 9):
        order = tuple(reversed(range(length)))
        for size in range(1, length):
            pool = Pool(size, order)
            history = {}
            for at, j in product(range(-4, 8), order):
                slot = pool.slot(at, j)
                if slot in history:
                    assert pool.neighbor(at, j, -1) == history[slot]
                    assert pool.neighbor(*history[slot], 1) == (at, j)
                history[slot] = at, j


@pytest.mark.parametrize("axis", [0, 1])
@pytest.mark.parametrize("path", [None, "AB"])
@pytest.mark.parametrize(
    "bk,batch,prefetch,slots", [(16, 1, 0, 1), (32, 2, 2, 2), (48, 3, 1, 3)]
)
def test_stream_reuse_is_safe_through_fill_and_tail(
    axis, path, bk, batch, prefetch, slots
):
    p, t, base = problem(axis, bk, batch, prefetch, slots, path)
    dedicated = lower(p, t, base)
    count = 0
    for spec in options(base, t.repeat_n):
        ir = lower(p, t, spec)
        verify(json.loads(json.dumps(ir)))
        assert allocation_period(p, t, spec) == rotation_period(ir)
        saved = sum(len(order) - size for _, size, order in spec.pools) * 8
        assert (
            saved
            == dedicated["resources"]["vgpr_slot_allocation"]
            - ir["resources"]["vgpr_slot_allocation"]
        )
        assert diagnose(ir, p, load_profile(None)) is None
        count += 1
    assert count


def test_reject_stream_slot_collision_and_wrong_previous_consumer():
    p, t, base = problem()
    spec = next(options(base, t.repeat_n))
    ir = lower(p, t, spec)
    for size, order in [
        (0, (0, 1, 2, 3)),
        (2, (0, 1, 2, 3)),
        (3, (0, 1, 1, 3)),
        (3, (0, 2, 3, 1)),
    ]:
        copy = deepcopy(ir)
        copy["schedule"]["structure"]["pools"] = copy["fragment_pools"] = (
            ("A", size, order),
        )
        with pytest.raises(ValueError):
            verify(copy)
    read = next(
        s
        for s in ir["phases"]["coreloop"]
        if s.get("fragment") == 3 and s["operand"] == "A"
    )
    read["after_issue"].clear()
    with pytest.raises(ValueError):
        verify(ir)


def test_overlapping_consumers_preclude_alias():
    p, t, spec = problem()
    single = replace(spec, cells=(tuple(range(t.repeat_m * t.repeat_n)),))
    assert not list(options(single, t.repeat_n))


@pytest.mark.parametrize("axis", [0, 1])
def test_reuse_windows_follow_successor_and_cross_slice(axis):
    from scheduler.pools import refill_windows, prioritize

    p, t, base = problem(axis)
    variants = list(options(base, t.repeat_n))
    # Each logical fragment spans two consecutive products. The opposite
    # side is a direct load and has only one product between uses.
    for spec in variants:
        size = spec.pools[0][1]
        assert refill_windows(spec, 1) == (1, (size - 1) * 2)
    entries = [("s", p, t, s, False) for s in reversed(variants)]
    ranked = list(prioritize(entries))
    assert set(ranked) == set(entries)
    assert ranked[0][3].pools[0][1] == 3


def test_allocation_axis_compatibility_and_errors(tmp_path):
    from scheduler.synthesis import load_space

    path = tmp_path / "axes.json"
    axes = load_space()
    assert set(axes.pop("allocations")) == {"streamed", "dedicated"}
    path.write_text(json.dumps(axes))
    assert load_space(path)["allocations"] == ["dedicated"]
    for values in ([], ["unknown"], ["streamed", "streamed"]):
        path.write_text(json.dumps(dict(axes, allocations=values)))
        with pytest.raises(ValueError):
            load_space(path)


@pytest.mark.parametrize("axis", [0, 1])
def test_same_refill_slack_keeps_copy_overlap_and_separate_publication(axis):
    from scheduler.pools import prioritize

    entries = []
    for slots, advance in ((1, 1), (2, 1), (2, 2)):
        p, t, base = problem(axis, slots=slots, prefetch=advance)
        side = base.staged
        base = replace(base, copies=1, rings=((side, slots, 1, advance, 1),))
        pooled = next(options(base, t.repeat_n))
        entries.append(("s", p, t, pooled, False))
    for seq in (entries, entries[::-1]):
        assert list(prioritize(seq)) == entries[::-1]


@pytest.mark.parametrize("axis", [0, 1])
def test_cache_pressure_sampling_only_changes_order(axis):
    from scheduler.pools import prioritize, isolated_cycles

    hw = load_profile(None)
    items = []
    for bk in (16, 32, 48, 64):
        p, t, s = problem(axis, bk)
        for spec in options(s, t.repeat_n):
            items.append(("s", p, t, spec, False))
        nominal, math = isolated_cycles(p, t, hw)
        bandwidth, math2 = isolated_cycles(
            p, t, dict(hw, gl2_read_GBs=2 * hw["gl2_read_GBs"])
        )
        assert math == math2
        assert 2 * bandwidth == nominal
        ir = lower(p, t, s)
        assert (
            math
            == t.repeat_m
            * t.repeat_n
            * (bk // 16)
            * ir["resources"]["operand_layout"]["cycles"]
        )
    low = list(prioritize(items, dict(hw, gl2_read_GBs=1)))
    high = list(prioritize(items, dict(hw, gl2_read_GBs=1e6)))
    assert low == list(prioritize(items))
    assert len(low) == len(high) == len(set(items))
    assert set(high) == set(low) == set(items)


@pytest.mark.parametrize("axis", [0, 1])
def test_no_isolated_bonus_without_refill_time(axis):
    from scheduler.pools import prioritize

    items = []
    for k in (16, 32, 64):
        p, t, base = problem(axis, k)
        for spec in options(base, t.repeat_n):
            items.append(("sample", p, t, spec, False))
    hw = load_profile(None)
    profile = dict(
        hw,
        gl2_read_GBs=1e6,
        cache_scenario="mall",
        chase_cycles=dict(hw["chase_cycles"], MALL=1e7),
    )
    for complementary in (True, False):
        assert list(prioritize(items, profile, complementary=complementary)) == list(
            prioritize(items)
        )
