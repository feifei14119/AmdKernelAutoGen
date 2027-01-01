"""No operator, GPU, timings, symbols or prior kernels required."""
from itertools import combinations, product

import pytest

from asm_opt.depctr import DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import witness as w
from asm_opt.test.test_causal_war import U, V, L, M, N, R, source

OTHER = "v_add_nc_u32 v13, v6, v7"
USE = "v_xor_b32 v14, v13, v0"
READ = "ds_load_b32 v6, v2"


def trial(*rows):
    p = parse(source(*rows))
    active = set(range(1, len(p.code) - 1))
    ((label, child, proof),) = w.variants(p, active)
    changed, inserted = proof["changed"], proof["inserted"]
    assert w.replay(p, active, changed, inserted) == (child, proof)
    for i in inserted:
        with pytest.raises(ValueError):
            w.replay(p, active, changed, [j for j in inserted if j != i])
    return label, changed, inserted


def test_mixed_waits_and_hard_writes():
    assert trial(U, V, DRAIN, L, M, DRAIN, R) == ("subset", [3], [])
    assert trial(U, DRAIN, L, M, N, DRAIN, R) == ("subset", [6], [])
    assert trial(U, DRAIN, "ds_store_b32 v2, v9", M, N, DRAIN, R) == ("subset", [6], [])
    assert trial(U, V, OTHER, DRAIN, L, USE, READ, M, DRAIN, R) == ("subset", [4], [7])


def test_irrelevant_prefixes_and_scope():
    # A repeated read of v3 would be a possible prefix, but there has
    # already been a protecting wait. v6 needs its own later wait.
    body = (U, V, OTHER, DRAIN, L, "s_waitcnt lgkmcnt(0)", "v_mov_b32 v15, v2",
            L, USE, READ)
    p = parse(source(*body))
    assert w._slots(p, set(range(1, 11))) == [8, 10]
    assert trial(*body) == ("guarded", [4], [10])
    assert not list(w.variants(p, set(range(1, 10))))
    # Subset repair never widens the caller's editing authority.
    assert not list(w.variants(parse(source(U, V, DRAIN, L, M, DRAIN, R)), {6}))


def test_branches_and_backedges_require_every_path():
    body = (U, "s_cbranch_scc0 .join", V, ".join:", DRAIN, L, M, N, DRAIN, R)
    assert trial(*body) == ("subset", [8], [])
    assert trial(".again:", L, "s_waitcnt lgkmcnt(0)", U, DRAIN, "s_cbranch_scc0 .again",
                 M, N, DRAIN, R) == ("subset", [8], [])
    assert trial(".again:", L, "s_waitcnt lgkmcnt(0)", U, V, DRAIN, "s_cbranch_scc0 .again",
                 M, DRAIN, R) == ("subset", [5], [])


def test_common_guard_and_redundancy():
    # Mandatory sites, shared alternatives and no dependence on traversal order.
    assert w._cover({0b011, 0b110, 0b010}) == {1}
    assert w._cover({0b011, 0b110, 0b101}) == {1, 2}
    assert not w._cover(set())


def test_no_relaxation_for_unsupported_effects_or_missing_proof():
    for extra in ["s_mov_b32 exec_lo, 0", "s_singleuse_vdst 1"]:
        assert not list(w.variants(parse(source(extra, U, V, DRAIN, L)), range(6)))
    assert not list(w.variants(parse(source(U, DRAIN, L)), range(4)))


def test_small_independent_domains_against_exhaustive_replay():
    # Four independent register slices. Compare the selected set with
    # every non-empty combination, using only the original proof gate.
    for eligible in product((False, True), repeat=4):
        body = []
        for i, enabled in enumerate(eligible):
            a = 8*i
            body.append(f"v_add_nc_u32 v{a+1}, v{a+2}, v{a+3}")
            if enabled:
                body.append(f"v_xor_b32 v{a+4}, v{a+1}, v{a+5}")
            body.extend([DRAIN, f"ds_load_b32 v{a+2}, v{a+6}"])
        p = parse(source(*body))
        active = set(range(1, len(p.code)-1))
        sites = [x.id for x in p.code if x.text == DRAIN]
        possible = []
        for n in range(1, len(sites)+1):
            for edits in combinations(sites, n):
                try:
                    w.replay(p, active, list(edits), [])
                except ValueError:
                    continue
                possible.append(list(edits))
        results = [z["changed"] for _, _, z in w.variants(p, active)]
        assert results == possible[-1:]
