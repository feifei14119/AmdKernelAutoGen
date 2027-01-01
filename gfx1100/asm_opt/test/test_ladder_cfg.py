"""All CFG producers count, including paths missing from the proposal loop."""
from copy import deepcopy

import pytest

from asm_opt.depctr import MODE2, DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import ladder


def load(counter, n):
    if counter == "vm":
        return f"global_load_b32 v{n}, v{n+20}, s[2:3]"
    return f"ds_load_b32 v{n}, v{n+20}"


def wait(counter, n=0):
    return f"s_waitcnt {counter}cnt({n})"


def use(n):
    return f"v_add_f32 v{n+70}, v{n}, v99"


def case(*ops):
    p = parse("\n".join((MODE2, *ops, DRAIN, "s_endpgm")))
    a = p.labels[".loop"]
    return p, [{"positions": list(range(a, len(p.code)-2))}], a


@pytest.mark.parametrize("c", ("vm", "lgkm"))
def test_loop_carried_reads_reordered_parent_and_tampering(c):
    a, b, d = (load(c, n) for n in (1, 2, 3))
    p, loops, i = case(a, b, ".loop:", wait(c), use(1), use(2), use(3),
                       DRAIN, a, d, "s_cbranch_scc0 .loop")
    _, child, proof = next(ladder.variants(p, loops, counter=c))
    row = proof["ladder"]
    assert row["policy"] == "cfg-first-use-v2"
    assert row["fixes"] == {str(i): 1}
    assert row["inserts"] == {str(i+2): 0}
    assert row["regions"][0][-1] == [[1, i+5], [2, i+6]]
    assert child == ladder.replay(p, loops, proof)
    fake = deepcopy(proof)
    fake["ladder"]["regions"][0][-1][-1].pop()
    with pytest.raises(ValueError):
        ladder.replay(p, loops, fake)
    # A changed order on the backedge now puts v1 in the youngest rank.
    q, loops, j = case(a, b, ".loop:", wait(c), use(1), use(2), use(3),
                       DRAIN, d, a, "s_cbranch_scc0 .loop")
    assert i == j
    with pytest.raises(ValueError):
        ladder.prove(q, loops, c, {i: 1}, {i+2: 0})
    assert not list(ladder.variants(q, loops, counter=c))


@pytest.mark.parametrize("c", ("vm", "lgkm"))
def test_right_align_different_lengths_partial_and_sentinel(c):
    a, b, d = (load(c, n) for n in (1, 2, 3))
    p, loops, i = case(a, "s_cbranch_scc1 .loop", b, d, wait(c, 2), wait(c, 63),
                       ".loop:", wait(c), use(1), use(2), use(3))
    # Short path still has a pending. Ignoring that path would expose v1.
    with pytest.raises(ValueError):
        ladder.prove(p, loops, c, {i: 1}, {i+2: 0})
    with pytest.raises(ValueError):
        ladder.prove(p, loops, c, {i: 63}, {i+2: 0})
    good = ladder.prove(p, loops, c, {i: 1}, {i+1: 0})
    assert good["ladder"]["regions"][0][-1] == [[3], [1, 4]]


@pytest.mark.parametrize("op", [
    "s_mov_b32 exec_lo, 0", "s_sendmsg sendmsg(1)", "s_waitcnt vmcnt(0) lgkmcnt(0)",
    "flat_load_b32 v63, v[54:55]", "global_load_b32 v13, v50, s[4:5] glc",
])
def test_unproven_queue_not_inherited(op):
    p, loops, i = case(load("vm", 1), op, ".loop:", wait("vm"), use(2), use(1))
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "vm", {i: 1}, {i+2: 0})


@pytest.mark.parametrize("op", ["ds_store_b32 v12, v13", "s_load_b32 s6, s[8:9], 0"])
def test_mixed_lgkm_partial_is_not_a_fifo_reset(op):
    p, loops, i = case(op, load("lgkm", 1), wait("lgkm", 1),
                       ".loop:", wait("lgkm"), use(2), use(1))
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "lgkm", {i: 1}, {i+2: 0})


@pytest.mark.parametrize("op", ["s_barrier", "v_mov_b32 v21, 0", "s_mov_b32 s2, 0",
                                 "ds_load_b32 v1, v30", "ds_store_b32 v34, v1"])
def test_close_before_conflict_or_barrier(op):
    p, loops, i = case(load("vm", 1), ".loop:", wait("vm"), use(2), op, use(1))
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "vm", {i: 1}, {i+3: 0})
    proof = ladder.prove(p, loops, "vm", {i: 1}, {i+2: 0})
    with pytest.raises(ValueError):
        ladder.replay(p, [*loops, {"positions": [i, i+1]}], proof)


def test_growing_queue_backedge_is_not_a_finite_prefix():
    p, loops, i = case(".again:", load("vm", 1), "s_cbranch_scc1 .again",
                       ".loop:", wait("vm"), use(2), use(1))
    assert ladder._incoming(p, "vm")[i] is None
    with pytest.raises(ValueError):
        ladder.prove(p, loops, "vm", {i: 1}, {i+2: 0})
