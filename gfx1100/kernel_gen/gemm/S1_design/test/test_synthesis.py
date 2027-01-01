import pytest

from gemm_pipeline import analyze_resources, lower_pipeline
from gemm_types import Problem, Tile
from hardware import PROFILE_PATH, load_profile
from scheduler.graph import Graph, Structure
from scheduler.program import validate_rotation
from scheduler.synthesis import operands, partition, proposals
from scheduler.verifier import verify


def test_bipartite_partition():
    for m, n in [(1, 5), (3, 3), (2, 6), (7, 2)]:
        for width in range(1, max(m, n) + 1):
            for axis in (0, 1):
                groups = partition(m, n, width, axis)
                assert sorted(k for g in groups for k in g) == list(range(m * n))
                assert all(0 < len(g) <= width for g in groups)
                assert len(operands(range(m * n), n)) == m + n


def product(path, k=640, batch=1, layout="rcr", grid=(2, 2)):
    p = Problem(576, 768, k, "fp16", layout, (0, 0, 0))
    slots = 2 if path else 0
    t = Tile(*grid, 2, 3, 32, bool(path), 0, False, slots, 0, slots, batch, 2)
    seed = ("seed", p, t, Structure(path, slots, int(bool(path))), False)
    spec = next(proposals(seed))[3]
    g = Graph(p, t, spec)
    assert not g.legal(tuple(reversed(g.reference())))
    return lower_pipeline(p, t, 2, graph=g, order=g.reference())


@pytest.mark.parametrize("path", ["", "A", "B", "AB"])
@pytest.mark.parametrize(
    "k,batch,layout,grid",
    [(16, 1, "rcr", (1, 1)), (146, 3, "rrr", (1, 4)), (640, 2, "crr", (2, 2))],
)
def test_product_rotation(path, k, batch, layout, grid):
    ir = product(path, k, batch, layout, grid)
    verify(ir)
    validate_rotation(ir)
    analyze_resources(ir, load_profile(PROFILE_PATH))


@pytest.mark.parametrize(
    "change",
    [
        "release",
        "war",
        "issue",
        "cells",
        "lead",
        "slots",
        "raw",
        "wait",
        "publish",
        "ring",
    ],
)
def test_independent_reconstruction(change):
    ir = product("AB")
    verify(ir)
    spec = ir["schedule"]["structure"]
    core = ir["phases"]["coreloop"]
    mac = next(x for x in core if x.get("release"))
    read = next(x for x in core if "fragment" in x)
    if change == "release":
        mac["release"].pop()
    if change == "war":
        read["after"].pop()
    if change == "issue":
        read["after_issue"].pop()
    if change == "cells":
        spec["cells"] = tuple(reversed(spec["cells"]))
    if change == "lead":
        spec["leads"] = ((2, 2), (1, 1, 1))
    if change == "slots":
        ir["rings"]["A"]["lds"] = 1
    if change == "raw":
        mac["after"].pop()
    if change == "wait":
        next(x for x in core if x["id"][0].startswith("ready"))["after"].pop()
    if change == "publish":
        next(x for x in core if x["op"] == "barrier")["after"].clear()
    if change == "ring":
        del ir["rings"]
    with pytest.raises(ValueError):
        verify(ir)


def test_configurable_cross_product_and_compact_copy(tmp_path):
    import json
    from itertools import product as cartesian

    from scheduler.synthesis import diagonal, load_space

    axes = ([1, 2, 3], ["A", "B"], [0, 3, 7, 9])
    assert sorted(diagonal(*axes)) == sorted(cartesian(*axes))
    space = load_space()
    space.update(
        pivots=["B"],
        widths=[1],
        orders=["diagonal"],
        depths=["seed"],
        leads=["seed"],
        rings=["seed"],
    )
    p = Problem(576, 768, 640, "fp16", "rcr", (0, 0, 0))
    t = Tile(2, 2, 2, 3, 32, True, 0, False, 2, 0, 2, 1, 2)
    seed = ("test", p, t, Structure("AB", 1, 1), False)
    (only,) = proposals(seed, space)
    g = Graph(p, t, only[3])
    ir = lower_pipeline(p, t, 2, graph=g, order=g.reference())
    assert all(len(row) == 1 for row in only[3].cells)
    verify(ir)
    validate_rotation(ir)
    cfg = tmp_path / "bad.json"
    for bad in ([], [0], [True], [1, 1], ["bad"]):
        cfg.write_text(json.dumps(dict(space, widths=bad)))
        with pytest.raises(ValueError):
            load_space(cfg)


def test_last_issue_war_preserves_math_service_and_transfer_counterfactual():
    from gemm_ops import OperationContext
    from scheduler.model import nodes, periodic, transfer_metrics

    ir = product("")
    hw = load_profile(PROFILE_PATH)
    analyze_resources(ir, hw)
    p = Problem(576, 768, 640, "fp16", "rcr", (0, 0, 0))
    groups = [
        nodes(ir["phases"]["coreloop"], OperationContext(ir, p, h))
        for h in (hw, dict(hw, war_release="last_issue"))
    ]
    old, new = [next(x for x in group if x.op == "wmma") for group in groups]
    assert old.costs == new.costs and old.span == new.span
    assert old.lag("wmma", False) == new.lag("wmma", False)
    assert (
        new.lag("global_load", True)
        == (new.count - 1) * new.span / new.count + new.costs["发射"] / new.count
    )
    assert new.lag("global_load", True) < old.lag("global_load", True)
    assert (
        len(
            {
                transfer_metrics(group, 1, 1, periodic(group, 1, 1))["transfer_cycles"]
                for group in groups
            }
        )
        == 1
    )


@pytest.mark.parametrize("path", ["", "A", "B", "AB"])
@pytest.mark.parametrize("k", [16, 134, 640])
def test_unrolled_output_remapping_and_cross_tile_edges(path, k):
    from scheduler.synthesis import load_space

    p = Problem(576, 768, k, "fp16", "rcr", (0, 0, 0))
    slots = 2 if path else 0
    t = Tile(2, 2, 2, 3, 32, bool(path), 0, False, slots, 0, slots, 3, 2)
    space = dict(load_space(), phases=["rotate"])
    seed = ("test", p, t, Structure(path, slots, int(bool(path))), False)
    spec = next(proposals(seed, space))[3]
    assert spec.phases and spec.cells != spec.phases[0]
    g = Graph(p, t, spec)
    ir = lower_pipeline(p, t, 2, graph=g, order=g.reference())
    analyze_resources(ir, load_profile(PROFILE_PATH))
    verify(ir)
    validate_rotation(ir)
    core = ir["phases"]["coreloop"]
    step = next(x for x in core if "release" in x and x["id"][1:] == [1, 0])
    step["after"].pop()
    with pytest.raises(ValueError):
        verify(ir)
    with pytest.raises(ValueError):
        validate_rotation(ir)


def test_web_partial_final_phase(tmp_path):
    import json
    import shutil
    import subprocess
    from pathlib import Path
    from scheduler.synthesis import load_space
    from gemm_pipeline import timing_templates

    if not shutil.which("node"):
        pytest.skip("Node unavailable")
    p = Problem(576, 768, 134, "fp16", "rcr", (0, 0, 0))
    t = Tile(2, 2, 2, 3, 32, True, 0, False, 2, 0, 2, 3, 2)
    space = dict(load_space(), phases=["rotate"])
    seed = ("test", p, t, Structure("AB", 2, 1), False)
    spec = next(proposals(seed, space))[3]
    g = Graph(p, t, spec)
    ir = lower_pipeline(p, t, 2, graph=g, order=g.reference())
    hw = dict(load_profile(PROFILE_PATH), war_release="last_issue")
    analyze_resources(ir, hw)
    ir["model_timing"] = timing_templates(ir, p, hw)
    root = Path(__file__).resolve().parents[1]
    script = (root / "pipeline_timing.js").read_text() + (
        root / "test/check_timing.js"
    ).read_text()
    subprocess.run(
        ["node", "-e", script], input=json.dumps([ir]), text=True, check=True
    )


@pytest.mark.parametrize("path", ["", "A", "B", "AB"])
def test_operand_phase_is_an_explicit_contract(path):
    hw = load_profile(PROFILE_PATH)
    ir = product(path)
    resources = analyze_resources(ir, hw)
    layout = resources["operand_layout"]
    assert layout["cycles"] == hw["wmma_issue_cycles"]
    assert resources["vgpr_est"] == resources["vgpr_slot_allocation"] + max(
        layout["addresses"], layout["holes"]
    )
    assert layout["relative"][2] % 2 == 0
    hw.pop("operand_layout")
    assert "operand_layout" not in analyze_resources(ir, hw)


@pytest.mark.parametrize("grid", [(1, 2), (1, 1), (2, 4)])
def test_no_extrapolation_of_register_phase(grid):
    assert "operand_layout" not in analyze_resources(
        product("", grid=grid), load_profile(PROFILE_PATH)
    )


@pytest.mark.parametrize("path", ["A", "B", "AB"])
@pytest.mark.parametrize(
    "slots,prefetch,copies", [(1, 0, 1), (1, 1, 1), (1, 2, 1), (1, 2, 2), (2, 0, 1)]
)
@pytest.mark.parametrize("lead,grid", [(1, (2, 2)), (2, (1, 1)), (2, (1, 4))])
def test_narrow_rings(path, slots, prefetch, copies, lead, grid):
    from scheduler.synthesis import uniform_product
    from gemm_model import evaluate_pipeline

    p = Problem(576, 768, 640, "fp16", "rcr", (0, 0, 0))
    t = Tile(*grid, 2, 3, 32, True, 0, False, prefetch, 0, slots, 2, 2)
    st = Structure(path, copies, 1, lead)
    seed = ("seed", p, t, st, False)
    for spec in [uniform_product(t, st), next(proposals(seed))[3]]:
        graph = Graph(p, t, spec)
        ir = lower_pipeline(p, t, 2, graph=graph, order=graph.reference())
        verify(ir)
        validate_rotation(ir)
        hw = load_profile(PROFILE_PATH)
        analyze_resources(ir, hw)
        assert evaluate_pipeline(ir, hw)["coreloop"]["cycles"] > 0
        if slots == 1:
            step = next(
                s
                for s in ir["phases"]["coreloop"]
                if s["id"][0].startswith("release") and s["op"] == "wait_lds"
            )
            step["after"].pop(0)
            with pytest.raises(ValueError):
                verify(ir)


@pytest.mark.parametrize("m,n", [(2, 3), (5, 2), (3, 3)])
@pytest.mark.parametrize("depth", [2, 3, 4])
def test_order_by_bank_reuse_gap(m, n, depth):
    from scheduler.synthesis import grouping, reuse_windows

    for axis in range(2):
        banks = tuple(
            (1 if axis == a else depth,) * size for a, size in enumerate((m, n))
        )

        def windows(pivot):
            cells = grouping(m, n, 1, pivot, "stripe")
            score = reuse_windows((cells,), banks, 1)
            mirror = grouping(n, m, 1, 1 - pivot, "stripe")
            assert score == reuse_windows((mirror,), banks[::-1], 1)
            return score

        assert windows(axis) > windows(1 - axis)


@pytest.mark.parametrize("m,n,width", [(1, 4, 2), (3, 5, 2), (4, 3, 3)])
@pytest.mark.parametrize("slices", [1, 2, 5])
def test_reuse_windows_matches_unrolled_groups(m, n, width, slices):
    from scheduler.synthesis import grouping, reuse_windows

    layouts = tuple(grouping(m, n, width, axis, "stripe") for axis in range(2))
    banks = (tuple(range(1, m + 1)), tuple(range(n, 0, -1)))
    time, starts, ends = 0, {}, {}
    for k in range(slices * len(layouts) + max(m, n)):
        for group in layouts[(k // slices) % len(layouts)]:
            for x, j in operands(group, n):
                starts.setdefault((k, x, j), time)
                ends[k, x, j] = time + len(group)
            time += len(group)
    expected = sorted(
        starts[k + banks["AB".index(x)][j], x, j] - end
        for (k, x, j), end in ends.items()
        if k < slices * len(layouts)
    )
    assert reuse_windows(layouts, banks, slices) == tuple(expected)


@pytest.mark.parametrize("batch,slices", [(1, 2), (2, 1), (3, 4), (4, 3)])
@pytest.mark.parametrize("rings", [(), ((1, 3),), ((2, 4), (3, 5))])
def test_physical_period_is_first_repeat(batch, slices, rings):
    from scheduler.program import bank_period

    depths = ((1, 3), (2, 4, 1))
    period = bank_period(batch, slices, rings, depths)

    def signature(q):
        return (
            q % batch,
            tuple(q % n for pair in rings for n in pair),
            tuple((q * slices) % d for bank in depths for d in bank),
        )

    assert signature(0) == signature(period)
    assert all(signature(q) != signature(0) for q in range(1, period))
