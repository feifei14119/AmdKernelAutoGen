"""Read-order and counter counterexamples with ordinary non-matrix operations."""

from copy import deepcopy

import pytest

from asm_opt.core import Edge, digest
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import bundle, ladder

G = "global_load_b32 v4, v0, s[4:5]"
H = "global_load_b32 v5, v0, s[4:5] offset:4"
A = "ds_load_b32 v6, v1"
B = "ds_load_b32 v7, v1 offset:4"
P = "v_add_nc_u32 v10, v4, v6"
Q = "v_xor_b32 v11, v5, v7"
W = "s_waitcnt vmcnt(0)"
L = "s_waitcnt lgkmcnt(0)"


def setup(*ops):
    p = parse("\n".join([MODE2, *ops, "s_endpgm"]))
    ids = list(range(1, len(p.code) - 1))
    return p, [{"positions": ids}], {"allowed": set(ids), "scopes": [ids]}


def variants(p, loops, kw):
    return {name: (q, z) for name, q, z in bundle.variants(p, loops, **kw)}


def forge(p, policy, order):
    return {
        "policy": policy,
        "order": [0, *order, len(p.code) - 1],
        "parent": digest(p.source),
    }


def test_complete_operands_keep_independent_queue_order():
    p, loops, kw = setup(G, H, A, B, W, L, P, Q)
    q, z = variants(p, loops, kw)["bundle_merge_slots"]
    assert [x.text for x in q.code[1:5]] == [G, A, H, B]
    assert bundle.replay(p, loops, z, **kw) == q
    assert not list(bundle.variants(q, loops, **kw))
    for counter in ("vm", "lgkm"):
        assert list(ladder.variants(q, loops, counter=counter))
    with pytest.raises(ValueError):
        bundle.replay(p, loops, forge(p, "merge", [2, 1, 3, 4, 5, 6, 7, 8]), **kw)
    with pytest.raises(ValueError):
        bundle.replay(p, loops, forge(p, "rank", [1, 3, 2, 4, 5, 6, 7, 8]), **kw)
    with pytest.raises(ValueError):
        bundle.replay(
            p, loops, z, extra=[Edge(2, 3, "Semantic", "required order")], **kw
        )
    with pytest.raises(ValueError):
        bundle.replay(p, loops, z, allowed=kw["allowed"] - {2}, scopes=[])
    with pytest.raises(ValueError):
        bundle.replay(p, loops, z, allowed=kw["allowed"], scopes=[[1, 2], [3, 4, 5, 6]])
    with pytest.raises(ValueError):
        bundle.replay(p, [{"positions": [1, 2]}, {"positions": [3, 4]}], z, **kw)
    with pytest.raises(ValueError):
        bundle.replay(p, loops, dict(z, parent="forged"), **kw)
    with pytest.raises(ValueError):
        bundle.replay(p, loops, dict(z, guards=[3]), **kw)


def test_disjoint_reads_require_full_wait_on_all_paths():
    p, loops, kw = setup(B, A, L, P, Q)
    q, _z = variants(p, loops, kw)["bundle_rank_slots"]
    assert q.code[1].text == A and q.code[2].text == B
    for middle in (
        ["s_waitcnt lgkmcnt(1)"],
        ["s_barrier"],
        ["s_cbranch_scc0 .miss", L, ".miss:"],
        [Q],
    ):
        p, loops, kw = setup(B, A, *middle, P, Q)
        order = list(range(1, len(p.code) - 1))
        order[:2] = [2, 1]
        with pytest.raises(ValueError):
            bundle.replay(p, loops, forge(p, "rank", order), **kw)


def test_address_producer_and_stride_anchored():
    p, loops, kw = setup("s_mov_b32 s4, s12", Q, G, W, P)
    q, _z = variants(p, loops, kw)["bundle_merge_early"]
    assert q.code[2].text == G
    with pytest.raises(ValueError):
        bundle.replay(p, loops, forge(p, "merge", [3, 1, 2, 4, 5]), **kw)
    p, loops, kw = setup(Q, DRAIN, G, W, P)
    with pytest.raises(ValueError):
        bundle.replay(p, loops, forge(p, "merge", [3, 2, 1, 4, 5]), **kw)


@pytest.mark.parametrize(
    "boundary",
    [
        "s_barrier",
        W,
        L,
        "ds_store_b32 v1, v9",
        "s_branch .next\n.next:",
        "s_delay_alu 0",
    ],
)
def test_never_escape_memory_or_control_boundaries(boundary):
    p, loops, kw = setup(H, boundary, A, L, W, P, Q)
    with pytest.raises(ValueError):
        bundle.replay(p, loops, forge(p, "merge", [3, 2, 1, 4, 5, 6, 7]), **kw)


def test_read_identity_known_even_if_immediate_parent_has_inserted_waits():
    order = [0, 2, 1, 3]
    parent = {
        "metadata": "meta",
        "pcs": [{"id": -1, "encoding": str(i)} for i in range(4)],
    }
    built = {"metadata": "meta", "pcs": [{"id": i, "encoding": str(i)} for i in order]}
    proof = {"order": order}
    bundle.check_binary(parent, built, proof)
    for k in ("id", "encoding"):
        bad = deepcopy(built)
        bad["pcs"][1][k] = 99
        with pytest.raises(ValueError):
            bundle.check_binary(parent, bad, proof)


def test_clause_cannot_split():
    p, loops, kw = setup(A, "s_clause 1", G, H, L, W, P, Q)
    with pytest.raises(ValueError):
        bundle.replay(p, loops, forge(p, "merge", [3, 2, 1, 4, 5, 6, 7, 8]), **kw)


def test_independent_full_regions_keep_block_wide_admission():
    # Each read pair is followed by a separate full wait. Keep the
    # conservative existing block-wide restriction on repeated destinations.
    p, loops, kw = setup(B, A, L, P, Q, DRAIN, B, A, L, P, Q)
    assert "bundle_rank_slots" not in variants(p, loops, kw)
    with pytest.raises(ValueError, match="DS overlap"):
        bundle.replay(
            p, loops, forge(p, "rank", [2, 1, 3, 4, 5, 6, 8, 7, 9, 10, 11]), **kw
        )
