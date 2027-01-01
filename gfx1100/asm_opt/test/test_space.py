from itertools import permutations
import pytest
from asm_opt.space import Space, reduce_edges


def group(ids, mode="ordered", strength="hard"):
    return dict(id="g", instructions=ids, ordering=mode, strength=strength)


def test_constraints():
    s = Space([0, 1, 0])
    assert s.count()["value"] == 3
    assert reduce_edges([0, 1, 3]) == (0, 1, 2)
    assert Space([0] * 5, [group([0, 1, 2], "ordered", "soft")]).count()["value"] == 20
    assert (
        Space([0] * 5, [group([0, 1, 2], "ordered", "soft")], relaxed=["g"]).count()["value"] == 120
    )
    for g in [group([1, 2], "atomic"), group([2], "pinned"), group([1, 2], "free")]:
        s = Space([0, 0, 1, 2, 4], [g])
        orders = [o for o in permutations(range(5)) if s.legal(o)]
        assert s.count()["value"] == len(orders)
        if g["ordering"] == "atomic":
            assert all(o.index(2) == o.index(1) + 1 for o in orders)
        if g["ordering"] == "pinned":
            assert all(o[2] == 2 for o in orders)
    g = group([0, 1], "equivalent")
    assert Space([0, 0, 3], [g], identities=["x", "x", "y"]).count()["value"] == 1
    for masks, labels in [([0, 0, 1], "xxy"), ([0, 0, 3], "xyz")]:
        with pytest.raises(ValueError):
            Space(masks, [g], identities=labels)
    with pytest.raises(ValueError):
        Space([2, 1])
    with pytest.raises(ValueError):
        Space([0, 0], [group([0, 1], "atomic", "soft")])


def test_schedule_modes():
    from asm_opt import schedule

    code = [f"s_mov_b32 s{i}, 0" for i in range(5)]
    groups = [group([0, 1, 2], "ordered", "soft")]
    for mode in ["exact", "exhaustive", "hybrid", "beam", "local"]:
        r = schedule(
            code,
            operation_groups=groups,
            algorithm=mode,
            relax_soft=False,
            waves=1,
            objective="elapsed",
        )
        assert r["scope"]["candidates"]["value"] == 20
        assert all(
            row["order"].index(0) < row["order"].index(1) < row["order"].index(2)
            for row in r["ranked"]
        )
        assert not r["model_optimal"]
    r = schedule(
        code, operation_groups=groups, algorithm="exhaustive", waves=1, objective="elapsed"
    )
    assert r["stats"]["evaluated"] == 120 and r["model_optimal"]
    for mode in ("beam", "exact", "hybrid"):
        r = schedule(
            code,
            operation_groups=[group([1, 2], "atomic")],
            algorithm=mode,
            waves=1,
            objective="elapsed",
        )
        assert all(x["order"].index(2) == x["order"].index(1) + 1 for x in r["ranked"])


def test_sync_domain_matches_independent_certification():
    from asm_opt.analysis import dependencies
    from asm_opt.frontend import parse
    from asm_opt.micro.proof import certify
    from asm_opt.micro.domain import Domain
    from asm_opt.test.test_micro import M0, D0, VM, LG

    for lines in [
        [D0, VM, M0, LG, "s_barrier"],
        [D0, LG, M0.replace("0:7", "40:47"), "s_mov_b32 s7, 3"],
        ["s_mov_b32 s1, 0", "v_add_f32 v3, v6, v8", "s_barrier", "v_mov_b32 v2, v3"],
    ]:
        p = parse("\n".join(lines))
        graph = dependencies(p)
        ids = list(range(len(lines)))
        domain = Domain(p, graph, ids, [ids])
        expected = {tuple(ids)}
        for seq in permutations(ids):
            try:
                certify(p, graph, list(seq), {}, set(ids), 1, [ids])
            except ValueError:
                continue
            expected.add(seq)
        result = domain.enumerate(200)
        assert result["complete"] and set(result["orders"]) == expected
        assert not domain.enumerate(1)["complete"]


def test_independent_region_product_and_soft():
    from asm_opt.analysis import dependencies
    from asm_opt.frontend import parse
    from asm_opt.micro.domain import Domain

    p = parse("\n".join(f"s_mov_b32 s{i}, 0" for i in range(6)))
    d = Domain(p, dependencies(p), range(6), [[0, 1, 2], [3, 4, 5]])
    assert len(d.enumerate(40)["orders"]) == 36
    assert len(d.enumerate(40, strict=True)["orders"]) == 1
    assert not d.accepts([3, 1, 2, 0, 4, 5])


def test_non_matrix_and_odd_domains():
    from asm_opt.analysis import dependencies
    from asm_opt.frontend import parse
    from asm_opt.micro.domain import Domain
    from asm_opt.micro.explore import explore
    from asm_opt.micro.neighborhood import Limits
    from asm_opt.reorder import edit
    from gpu_sim.fast import Model
    from gpu_sim.profile import load
    from asm_opt.test.test_micro import M0

    for a, b in ((7, 5), (13, 8), (5, 0)):
        code = [f"ds_load_b32 v{70+i}, v50" for i in range(a)]
        code += (
            [M0.replace("_f16", "_bf16")] * b
            if b
            else ["v_add_f32 v3, v1, v2", "s_mov_b32 s1, 7", "s_barrier", "v_mov_b32 v5, v6"]
        )
        code += ["s_waitcnt lgkmcnt(0)"]
        p = parse("\n".join(code))
        graph = dependencies(p)
        ids = list(range(len(code)))
        d = Domain(p, graph, ids, [ids])
        for relax in ("strict", "adaptive", "free"):
            rows, stats = explore(
                p,
                graph,
                ids,
                [dict(positions=ids, period=1)],
                Model(load()),
                3,
                Limits(80, 16, 3, 0, local=4, relaxation=relax),
                domain=d,
            )
            assert len(rows) > 1
            assert bool(stats["targeted"]) == (relax == "adaptive")
            assert all(
                d.accepts(edit(len(ids), r["actions"], "L2", [])[0], relax == "strict")
                for r in rows
            )


def test_vm_packet_permutations_require_full_completion():
    from asm_opt.analysis import dependencies
    from asm_opt.frontend import parse
    from asm_opt.micro.domain import Domain

    loads = [f"global_load_b32 v{i}, v10, s[4:5]" for i in range(3)]
    for suffix, expected in [
        (["s_waitcnt vmcnt(0)"], 6),
        (["s_waitcnt vmcnt(1)", "s_waitcnt vmcnt(0)"], 1),
        (["v_add_f32 v7, v0, v1", "s_waitcnt vmcnt(0)"], 1),
        (["s_barrier", "s_waitcnt vmcnt(0)"], 1),
        ([], 1),
    ]:
        p = parse("\n".join(loads + suffix))
        d = Domain(p, dependencies(p), range(3), [[0, 1, 2]])
        assert len(d.enumerate(10)["orders"]) == expected
        assert len(d.enumerate(10, strict=True)["orders"]) == 1


def test_pair_inversions_without_templates():
    from asm_opt.analysis import dependencies
    from asm_opt.frontend import parse
    from asm_opt.micro.domain import Domain
    from asm_opt.reorder import edit

    p = parse("s_mov_b32 s1, 0\ns_mov_b32 s2, s1\ns_mov_b32 s3, 0\ns_mov_b32 s4, s3")
    d = Domain(p, dependencies(p), range(4), [list(range(4))])
    assert not list(d.inversions())
    orders = [edit(4, acts, "L2", [])[0] for _, acts in d.inversions(strict=False)]
    assert len(orders) == 4
    assert [2, 3, 0, 1] in orders
    assert all(d.accepts(seq) and seq.index(0) < seq.index(1) for seq in orders)


def test_scoped_exact_keeps_every_legal_order():
    from asm_opt.analysis import dependencies
    from asm_opt.frontend import parse
    from asm_opt.micro.scoped import shortlist
    from asm_opt.micro.neighborhood import Limits
    from gpu_sim.fast import Model
    from gpu_sim.profile import load

    p = parse("s_mov_b32 s1, 0\ns_mov_b32 s2, s1\ns_mov_b32 s3, 0")
    ids = list(range(3))
    for policy, n in (("strict", 1), ("adaptive", 3)):
        rows, stats = shortlist(
            p, dependencies(p), ids, 7, Model(load()), [ids], [dict(positions=ids, period=1)],
            Limits(4, 4, 2, 0, relaxation=policy), lambda row: (1, True)
        )
        assert stats["exact"]["complete"] and stats["exact"]["leaves"] == n
        assert stats["refinement"]["attempts"] == len(rows) == n


def test_unscored_has_no_template_dependency_or_soft_bypass():
    from asm_opt.analysis import dependencies
    from asm_opt.frontend import parse
    from asm_opt.micro.neighborhood import Limits
    from asm_opt.micro.scoped import unscored
    from asm_opt.reorder import edit

    p = parse("v_mov_b32 v1, v9\nv_mov_b32 v2, v9\ns_mov_b32 s1, 1")
    ids = list(range(3))
    for mode in ("strict", "adaptive", "free"):
        limits = Limits.preset("smoke", structural_hints=False, relaxation=mode)
        candidates = list(unscored(p, dependencies(p), ids, [ids], limits))
        assert candidates and all(f.startswith("dag_pair_") for f, _ in candidates)
        orders = [edit(3, acts, "L2", [])[0] for _, acts in candidates]
        assert ([1, 0, 2] in orders) == (mode == "free")
        assert [0, 2, 1] in orders
