from itertools import permutations

from asm_opt.frontend import parse
from asm_opt_plugin.fragments import epoch_edges


def test_projection_equals_replay_even_without_matrix_instructions():
    p = parse(
        "\n".join(
            [
                "ds_load_b32 v1, v0",
                "v_mov_b32 v6, v7",
                "ds_load_b32 v2, v0",
                "s_waitcnt lgkmcnt(0)",
                "s_barrier",
                "s_mov_b32 s1, 3",
                "v_mov_b32 v5, v2",
            ]
        )
    )
    ids = list(range(len(p.code)))
    edges = list(epoch_edges(p.code, ids))
    assert all(e.origin == "gemm" and e.kind == "Semantic" for e in edges)
    for order in permutations(ids):
        legal = (
            set(order[:3]) == {0, 1, 2}
            and order.index(0) < order.index(2)
            and order[3:5] == (3, 4)
        )
        assert all(order.index(e.src) < order.index(e.dst) for e in edges) == legal


def test_crossing_uses_all_paths_and_pending_versions():
    import pytest
    from asm_opt.analysis import dependencies
    from asm_opt_plugin.fragments import guarded_edges, replay_epochs

    p = parse(
        "global_load_b32 v2, v0, s[0:1]\ns_waitcnt vmcnt(0)\ns_add_u32 s4, s5, 1\nv_mov_b32 v6, v2"
    )
    g = dependencies(p)
    ids = list(range(4))
    edges = {(e.src, e.dst) for e in guarded_edges(p, g, ids)}
    assert (1, 2) not in edges and (1, 3) in edges and (0, 1) in edges
    replay_epochs(p, g, ids, [0, 2, 1, 3])
    with pytest.raises(ValueError):
        replay_epochs(p, g, ids, [0, 3, 1, 2])
    with pytest.raises(ValueError):
        replay_epochs(p, g, ids, [1, 0, 2, 3])


def test_request_reversal_needs_full_drain():
    import pytest
    from asm_opt.analysis import dependencies
    from asm_opt_plugin.fragments import replay_epochs

    for limit in (0, 1):
        p = parse(
            f"global_load_b32 v3, v0, s[0:1]\nglobal_load_b32 v4, v0, s[0:1]\ns_waitcnt vmcnt({limit})"
        )
        g = dependencies(p)
        if not limit:
            replay_epochs(p, g, [0, 1, 2], [1, 0, 2])
        else:
            with pytest.raises(ValueError):
                replay_epochs(p, g, [0, 1, 2], [1, 0, 2])


def test_isa_adapter_resource_fingerprint():
    from pathlib import Path
    from asm_opt.plugin import load
    adapter, fingerprint = load(Path(__file__).resolve().parents[1] / "l2")
    assert adapter.api_version and len(fingerprint) == 64


def test_read_permutations_agree_with_counter_and_register_constraints():
    import pytest
    from asm_opt.analysis import dependencies
    from asm_opt_plugin.fragments import guarded_edges, replay_epochs

    for op, addr, counter in (
        ("ds_load_b32", "v0", "lgkm"),
        ("global_load_b32", "v0, s[0:1]", "vm"),
    ):
        for limit, dst in ((0, 4), (1, 4), (0, 3), (0, 0)):
            p = parse(
                f"{op} v3, {addr}\n{op} v{dst}, {addr}\ns_waitcnt {counter}cnt({limit})"
            )
            g = dependencies(p)
            ids = [0, 1, 2]
            edges = {(e.src, e.dst) for e in guarded_edges(p, g, ids)}
            legal = limit == 0 and dst == 4
            assert ((0, 1) not in edges) == legal
            if legal:
                replay_epochs(p, g, ids, [1, 0, 2])
            else:
                with pytest.raises(ValueError):
                    replay_epochs(p, g, ids, [1, 0, 2])


def test_counter_projection_and_guarded_replay():
    import pytest
    from asm_opt.analysis import dependencies
    from asm_opt.micro.domain import Domain
    from asm_opt.micro.proof import certify
    from asm_opt_plugin.fragments import guarded_edges, replay_epochs

    g = "global_load_b32 v2, v10, s[0:1]"
    r = "ds_load_b64 v[4:5], v20"
    s = "ds_store_b32 v60, v61"
    vm = "s_waitcnt vmcnt(2)"
    lg = "s_waitcnt lgkmcnt(1)"
    p = parse("\n".join([g, vm, r, s, lg]))
    graph = dependencies(p)
    ids = list(range(len(p.code)))
    edges = list(guarded_edges(p, graph, ids))
    domain = Domain(p, dependencies(p, edges), ids, [ids])
    for seq in permutations(ids):
        pos = seq.index
        ok = pos(0) < pos(1) < pos(4) and pos(2) < pos(3) < pos(4)
        assert domain.accepts(seq) == ok
        assert all(pos(e.src) < pos(e.dst) for e in edges) == ok
        if ok:
            replay_epochs(p, graph, ids, seq)
            if list(seq) != ids:
                certify(p, domain.graph, seq, {}, set(ids), 2, [ids])
        else:
            with pytest.raises(ValueError):
                replay_epochs(p, graph, ids, seq)

    for lines, seq in [
        ([r, lg, g.replace("v10", "v4")], [0, 2, 1]),
        ([g, vm, s.replace("v61", "v2")], [0, 2, 1]),
        ([r, "s_barrier", g], [2, 1, 0]),
        ([g, "flat_load_b32 v8, v[10:11]"], [1, 0]),
        ([r, ".label:", g], [1, 0]),
        ([g, r, g.replace("v2,", "v3,"), "s_waitcnt vmcnt(0)"], [2, 1, 0, 3]),
    ]:
        p = parse("\n".join(lines))
        with pytest.raises(ValueError):
            replay_epochs(p, dependencies(p), list(range(len(p.code))), seq)
