"""A partial wait only certifies a cut *after* its own instruction."""

import pytest

from asm_opt.analysis import cfg, requests
from asm_opt.depctr import MODE2, DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import bridge

USE = "v_add_f32 v30, v1, v25"
A = "ds_load_b32 v1, v20"
B = "ds_load_b32 v2, v21"
WAIT = "s_waitcnt lgkmcnt(0)"
PART = "s_waitcnt lgkmcnt(1)"


def parent(*ops):
    return parse("\n".join([MODE2, *ops, DRAIN, "s_endpgm"]))


def hoist(p, src, dst):
    seq = list(range(len(p.code)))
    seq.insert(dst, seq.pop(src))
    return seq


@pytest.mark.parametrize("counter", ["vm", "lgkm"])
def test_completed_prefix_never_certifies_its_own_wait(counter):
    a, b = (A, B) if counter == "lgkm" else (
        "global_load_b32 v1, v20, s[2:3]", "global_load_b32 v2, v21, s[2:3]"
    )
    p = parent(a, b, f"s_waitcnt {counter}cnt(1)", f"s_waitcnt {counter}cnt(0)", USE)
    before = requests(p.code, cfg(p)[0])
    seq = hoist(p, 5, 4)
    with pytest.raises(ValueError):
        bridge.check(p, seq)
    bridge.check(p, seq, fifo=True)
    with pytest.raises(ValueError):
        bridge.check(p, hoist(p, 5, 3), fifo=True)
    with pytest.raises(ValueError):
        bridge.check(p, hoist(p, 4, 3), fifo=True)
    loops = [{"positions": list(range(1, 7))}]
    assert any(d["depctr"]["merged_order"] == seq for _,_,d in bridge.variants(p, loops, fifo=True))
    assert bridge.wait_view(p) == requests(p.code, cfg(p)[0]) == before


@pytest.mark.parametrize("op", [
    "v_mov_b32 v2, v31", "v_mov_b32 v21, v31", "v_mov_b32 v31, v2",
])
def test_remaining_rank_conflicts(op):
    p = parent(A, B, PART, WAIT, op)
    with pytest.raises(ValueError):
        bridge.check(p, hoist(p, 5, 4), fifo=True)


@pytest.mark.parametrize("mixed", [
    "ds_store_b32 v22, v33", "s_load_b32 s6, s[8:9], 0",
    "v_cmpx_eq_f32 vcc_lo, v9, v8", "s_mov_b32 exec_lo, 1",
    "s_sendmsg sendmsg(1)", "flat_load_b32 v60, v[62:63]",
])
def test_mixed_before_partial_retains_opaque_or_conservative_set(mixed):
    p = parent(A, mixed, B, PART, WAIT, USE)
    with pytest.raises(ValueError):
        bridge.check(p, hoist(p, 6, 5), fifo=True)


@pytest.mark.parametrize("op", ["s_waitcnt lgkmcnt(63)", "s_waitcnt vmcnt(1)", "s_barrier"])
def test_neither_sentinel_nor_barrier_nor_other_counter_completes(op):
    p = parent(A, B, op, WAIT, USE)
    with pytest.raises(ValueError):
        bridge.check(p, hoist(p, 5, 4), fifo=True)


def test_short_path_and_backedge_can_both_supply_the_newest_producer():
    p = parent(A, "s_cbranch_scc1 .next", B, ".next:", PART, WAIT, USE)
    assert set(bridge.wait_view(p, fifo=True)[5]["possible"]) == {1, 3}
    with pytest.raises(ValueError):
        bridge.check(p, hoist(p, 6, 5), fifo=True)
    p = parent(A, B, ".loop:", PART, WAIT, USE, DRAIN, B, A, "s_cbranch_scc1 .loop")
    assert set(bridge.wait_view(p, fifo=True)[4]["possible"]) == {2, 8}
    with pytest.raises(ValueError):
        bridge.check(p, hoist(p, 5, 4), fifo=True)


def test_wait_view_cache_does_not_authorize_across_paths():
    p = parent(A, B, PART, WAIT, USE)
    cold = bridge.wait_view(p, fifo=True)
    q = bridge.wait_view(p, fifo=True)
    q[4]["possible"].clear()
    q[4]["limits"].clear()
    assert bridge.wait_view(p, fifo=True) == cold
    assert bridge.wait_view(p)[4]["possible"] == [1,2]
    p = parent(A, B, "s_cbranch_scc1 .Lafter", PART, ".Lafter:", WAIT, USE)
    assert bridge.wait_view(p, fifo=True)[5]["possible"] == [1,2]
    p.labels[".Lafter"] = 4
    assert bridge.wait_view(p, fifo=True)[5]["possible"] == [2]


def test_partial_fifo_reuses_queue_facts_but_rechecks_live_abi():
    from dataclasses import replace
    from asm_opt.test.test_causal_war import source, U, V, W, L

    p = parse(source(U, V, W, L, WAIT))
    before = bridge.wait_view(p, fifo=True)
    hits = bridge._snapshot.cache_info().hits
    assert bridge.wait_view(p, fifo=True) == before
    assert bridge._snapshot.cache_info().hits > hits
    with pytest.raises(ValueError):
        bridge.wait_view(replace(p, source=p.source.replace("--gfx1100", "--gfx1200")), fifo=True)
