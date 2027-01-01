"""Exercise the actual synthesis and physical lowering without a GPU."""

import pytest

from S3_asm.generate import StaticInput, Unsupported
from S3_asm.lower import emit, flat_program
from S3_asm.product import Product, admit, render
from S3_asm.product_isa import Requests
from asm_opt_plugin.mapping import mapping_for
from gemm_pipeline import analyze_resources, lower_pipeline
from gemm_types import Problem, Tile
from hardware import PROFILE_PATH, load_profile
from scheduler.graph import Graph, Structure
from scheduler.synthesis import proposals


def baseline(path, grid=(1, 4), repeats=(2, 3), problem=None):
    problem = problem or Problem(576, 768, 640, "fp16", "rcr", (0, 0, 0))
    slots = 3 if path else 0
    tile = Tile(*grid, *repeats, 32, bool(path), 0, False, slots, 0, slots, 2, 2)
    seed = ("seed", problem, tile, Structure(path, slots, int(bool(path))), False)
    spec = next(
        x[3]
        for x in proposals(seed)
        if x[3].phases and (path != "AB" or len({r[1:] for r in x[3].rings}) == 2)
    )
    graph = Graph(problem, tile, spec)
    ir = lower_pipeline(problem, tile, 2, graph=graph, order=graph.reference())
    resources = analyze_resources(ir, load_profile(PROFILE_PATH))
    ir.update(
        symbol="s_test", launch_contract=dict(shape="full_tiles", ld_multiple=[8, 8, 1])
    )
    c = dict(
        grid=ir["grid"],
        threads=32 * grid[0] * grid[1],
        lds=resources["lds_bytes"],
        kernel_symbol="gemm_test",
    )
    return StaticInput(c, ir, 32, slots)


@pytest.mark.parametrize("path", ["", "A", "B", "AB"])
def test_product_pair(path, tmp_path):
    b = admit(baseline(path))
    r = Product(b)
    assert r.period % 2 == 0
    for side in "AB":
        for j, d in enumerate(r.depths[side]):
            assert (
                len(
                    {
                        r.slot(side, j, q, sub)
                        for q in range(r.period)
                        for sub in range(r.slices)
                    }
                )
                == d
            )
            assert r.slot(side, j, 0, 0) == r.slot(side, j, r.period, 0)
    assert r.name in render(b, "hip")
    p, flat = emit(b, tmp_path)
    assert p.code[0].dep_mode == flat.code[0].dep_mode == 2
    with pytest.raises(ValueError, match="flat kernel drift"):
        flat_program(p, (tmp_path / "gemm_test.flat.s").read_text() + "\n")
    from asm_opt.core import read

    doc = read(tmp_path / "gemm_test.semantic.json")
    with pytest.raises(ValueError, match="missing semantic contract"):
        mapping_for(flat, b, None)
    mapping = mapping_for(flat, b, doc)
    assert mapping.period == r.period
    assert mapping.check(list(range(len(flat.code))))
    doc["instructions"][0]["writes"].append("s9")
    with pytest.raises(ValueError, match="binding drift"):
        mapping_for(flat, b, doc)
    b.pipe["launch_contract"]["shape"] = "other"
    with pytest.raises(Unsupported):
        admit(b)


def test_wait_suffix():
    requests = Requests()
    wait = dict(op="wait_vmem", after=[("prior",)])
    requests.add(("first",), 3)
    assert requests.wait(wait) == ["s_waitcnt vmcnt(3)"]
    requests.add(("second",), 2)
    assert requests.wait(wait) == []
    wait["after"] = [("first",)]
    assert requests.wait(wait) == ["s_waitcnt vmcnt(2)"]
    assert requests.wait(dict(wait, max_outstanding=0)) == ["s_waitcnt vmcnt(0)"]
    requests.add(("more",), 70)
    assert requests.wait(dict(wait, op="wait_lds", after=[("more",)])) == [
        "s_waitcnt lgkmcnt(0)"
    ]


def test_selection(tmp_path, monkeypatch):
    from S3_asm import verify_products as runner
    from asm_opt.core import save

    monkeypatch.setattr(runner, "validate_plan", lambda _: None)
    rows = [
        dict(symbol=name, ir_sha256=name, frozen_ir=ir)
        for name, ir in [
            ("old", {}),
            ("direct", {"rings": {}}),
            ("lds", {"rings": {"A": {}}}),
            ("other", {"rings": {}}),
        ]
    ]
    plan = tmp_path / "plan.json"
    save(plan, dict(candidates=rows, validation_order=["old", "lds", "direct"]))
    assert set(runner.select([plan, plan], None)) == {"direct", "lds"}
    with pytest.raises(ValueError, match="validation_order"):
        runner.select([plan], ["other"])
    save(tmp_path / "selection.json", {})
    with pytest.raises(ValueError, match="resume selection"):
        runner.run([plan], tmp_path, ["direct"], True)


def test_semantic_metamorphisms(tmp_path):
    from copy import deepcopy
    from asm_opt.core import read
    from asm_opt.frontend import parse
    from asm_opt.semantic import contract
    from asm_opt_plugin.semantics import check
    from S5_isaOpt.measure_core import stamp

    b = admit(baseline("AB"))
    p, f = emit(b, tmp_path)
    d = read(tmp_path / "gemm_test.semantic.json")
    for text in (p.source.replace("step_", "body_"), f.source):
        changed = parse(
            text.replace(".Lperiod", ".Lmain")
            .replace(".Ltail", ".Lfinal")
            .replace(".Lconsume", ".Ljoin")
        )
        mapped = mapping_for(changed, b, d)
        assert check(mapped, list(range(len(changed.code))))
    assert "s_getreg_b32 s40" in stamp(changed.source, 576, 768)
    for key in ("consumes", "sub", "tile"):
        forged = deepcopy(d)
        op = next(
            r["operation"]
            for r in forged["instructions"]
            if r["phase"] == 0 and (r["operation"] or {}).get("purpose") == "wmma"
        )
        op[key] = [] if key == "consumes" else -1
        with pytest.raises(ValueError):
            mapping_for(f, b, forged)
    # Rebuild a new packet after swapping two independent accumulators.
    m = mapping_for(f, b, d)
    ids = list(range(len(f.code)))
    a = next(
        i
        for i in m.steady
        if f.code[i].kind == f.code[i + 1].kind == "wmma"
        and set(f.code[i].writes).isdisjoint(f.code[i + 1].writes)
    )
    ids[a], ids[a + 1] = ids[a + 1], ids[a]
    check(m, ids)
    trial = parse(f.render(ids, flat=True))
    projected = contract(
        trial,
        entry=d["entry"],
        design=d["design"],
        steps=d["steps"],
        loops=d["loops"],
        operations={i: m.ops[j] for i, j in enumerate(ids)},
        attributes=d["attributes"],
    )
    mapping_for(trial, b, projected)
    with pytest.raises(ValueError):
        mapping_for(trial, b, d)


@pytest.mark.parametrize("grid", [(1, 1), (1, 2), (2, 2), (2, 4), (3, 4)])
def test_wave_grid_separate_from_clock_worker(tmp_path, grid):
    from asm_opt.core import read
    from S3_asm.static_search import StaticPaths
    from asm_opt.analysis import dependencies
    from asm_opt.micro.domain import Domain

    b = admit(baseline("", grid))
    _, f = emit(b, tmp_path)
    m = mapping_for(f, b, read(tmp_path / "gemm_test.semantic.json"))
    ctx = StaticPaths(m, list(range(len(f.code))))
    g = dependencies(f, ctx.constraints(f))
    domain = Domain(f, g, ctx.allowed, ctx.sync_scopes(), ctx.operation_groups())
    assert domain.regions and all(
        path["waves"] == grid[0] * grid[1] for path in ctx.loops()
    )


@pytest.mark.parametrize("path", ["", "A", "B", "AB"])
def test_address_holes_do_not_overlap_operands(path):
    from S3_asm.product_isa import addresses, accumulator_base

    b = baseline(path)
    r = Product(b)
    _, addr = addresses(r)
    acc = accumulator_base(r, addr)
    occupied = []
    for side in "AB":
        for j, d in enumerate(r.depths[side]):
            start = r.frag[side, j]
            occupied.extend(range(start, start + 8 * d))
        if side in r.rings:
            start = r.copy[side]
            occupied.extend(
                range(start, start + 4 * r.packs[side] * r.rings[side]["copy"])
            )
    occupied.extend(range(acc, acc + r.acc_count))
    occupied.extend(addr.values())
    assert sorted(occupied) == list(range(b.pipe["resources"]["vgpr_est"]))
    assert min(addr.values()) >= 8


@pytest.mark.parametrize("side", ["A", "B"])
@pytest.mark.parametrize("size", [2, 3])
def test_shared_stream_slots_and_versions(tmp_path, side, size):
    from dataclasses import replace
    from asm_opt.core import read
    from scheduler.pools import options
    from scheduler.synthesis import grouping, uniform_product, allocation_period

    p = Problem(768, 768, 320, "fp16", "rcr", (0, 0, 0))
    axis = "AB".index(side)
    m, n = (4, 2) if not axis else (2, 4)
    t = Tile(2, 2, m, n, 16, True, 0, False, 2, 0, 2, 1, 1)
    spec = uniform_product(t, Structure(side, 2, 1, 1))
    cells = tuple(reversed(grouping(m, n, 1, axis, "stripe")))
    pooled = next(
        s for s in options(replace(spec, cells=cells), n) if s.pools[0][1] == size
    )
    graph = Graph(p, t, pooled)
    ir = lower_pipeline(p, t, 1, graph=graph, order=graph.reference())
    res = analyze_resources(ir, load_profile(PROFILE_PATH))
    ir.update(
        symbol="stream", launch_contract=dict(shape="full_tiles", ld_multiple=[8, 8, 1])
    )
    c = dict(
        grid=ir["grid"], threads=128, lds=res["lds_bytes"], kernel_symbol="stream_test"
    )
    b = admit(StaticInput(c, ir, t.bk, t.lds_buffers))
    prod = Product(b)
    assert prod.period == allocation_period(p, t, pooled)
    base = prod.frag[side, None]
    for at in range(2 * prod.period):
        for rank, j in enumerate(pooled.pools[0][2]):
            assert prod.slot(side, j, at, 0) == base + 8 * ((at * 4 + rank) % size)
    assert f"Half16 pool{side}[{size}]" in render(b, "hip")
    _, flat = emit(b, tmp_path)
    doc = read(tmp_path / "stream_test.semantic.json")
    mapping = mapping_for(flat, b, doc)
    assert mapping.period == prod.period
    assert mapping.check(list(range(len(flat.code))))
    doc["attributes"]["fragment_pools"][0][1] += 1
    with pytest.raises(ValueError):
        mapping_for(flat, b, doc)


@pytest.mark.parametrize("path", ["A", "B", "AB"])
def test_store_translation_reserves_only_distinct_bases(path, tmp_path):
    from asm_opt.core import read
    from S3_asm.product_isa import addresses
    from operand_profile import STORE_POLICY

    b = baseline(path)
    original = Product(b)
    old = b.pipe["resources"]
    assert "store_period" not in old["operand_layout"]
    hw = dict(load_profile(PROFILE_PATH), store_addressing=STORE_POLICY)
    resources = analyze_resources(b.pipe, hw)
    r = Product(b)
    _, addr = addresses(r)
    saved = 0
    for x in path:
        for pack in range(r.packs[x]):
            owner, shift = r.store_address(x, pack)
            assert ("store", x, owner) in addr
            assert ("global", x, pack) in addr
            if owner != pack:
                saved += 1
                assert ("store", x, pack) not in addr
                assert shift > 0
    assert old["vgpr_est"] - resources["vgpr_est"] == saved
    assert r.period == original.period
    assert len(addr) == resources["operand_layout"]["addresses"]
    _, flat = emit(b, tmp_path)
    mapping = mapping_for(flat, b, read(tmp_path / "gemm_test.semantic.json"))
    assert mapping.check(list(range(len(flat.code))))


@pytest.mark.parametrize("path,grid", [("A", (4, 1)), ("B", (1, 4)), ("AB", (2, 2))])
def test_global_bases_for_address_constrained_products(path, grid, tmp_path):
    from asm_opt.core import read
    from S3_asm.product_isa import addresses
    from operand_profile import STORE_POLICY, GLOBAL_POLICY

    b = baseline(path, grid)
    hw = dict(load_profile(PROFILE_PATH), store_addressing=STORE_POLICY)
    old = analyze_resources(b.pipe, hw)
    hw.update(global_addressing=GLOBAL_POLICY)
    assert analyze_resources(b.pipe, hw) == old
    hw["vgpr_limit"] = old["vgpr_est"] - 1
    updated = analyze_resources(b.pipe, hw)
    layout = updated["operand_layout"]
    assert old["vgpr_est"] - updated["vgpr_est"] == layout["global_saved"] > 0
    r = Product(b)
    _, addr = addresses(r)
    assert len(addr) == layout["addresses"]
    from asm_opt.frontend import parse
    core = [x.text for x in parse(render(b, "s")).code]
    for side in layout["global_periods"]:
        lane = "AB".index(side)
        stride = 33 + lane
        assert any(f"s_mul_i32 s{stride}, s{13 + lane}," in x for x in core)
        assert f"s_add_u32 s22, s22, s{stride}" in core
        assert f"s_addc_u32 s23, s23, 0" in core
        for i in range(r.packs[side]):
            owner, _ = r.global_address(side, i)
            assert ("global", side, owner) in addr
    _, flat = emit(b, tmp_path)
    mapping = mapping_for(flat, b, read(tmp_path / "gemm_test.semantic.json"))
    assert mapping.check(list(range(len(flat.code))))


@pytest.mark.parametrize("path", ["", "A", "B", "AB"])
def test_product_store_address_reuse(path):
    from asm_opt.frontend import parse
    code = parse(render(admit(baseline(path)), "s"))
    tail = code.code[code.labels[".Lconsume"]:]
    assert tail[1].text == "s_waitcnt_depctr depctr_va_vdst(0)"
    live = set()
    for insn in tail:
        if insn.text == "s_waitcnt_vscnt null, 0":
            live.clear()
        assert not live.intersection(insn.writes)
        if insn.op == "global_store_b32":
            live.update(insn.reads)
    assert not live
