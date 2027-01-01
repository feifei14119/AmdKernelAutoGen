"""Ordered issue is insufficient. Require a counted, completed successor."""

import pytest
from gpu_sim.retirement import source_before_completion, guaranteed_domain
from asm_opt.depctr import DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import lookahead, witness
from asm_opt.test.test_causal_war import U, M, N, L, R, W, source, check, reject

X = "v_add_nc_u32 v11, v4, v8"
Y = N.replace("32:39", "40:47")


@pytest.mark.parametrize("a,b,load", [(M, Y, R), (U, X, L)])
def test_distinct_results_do_not_require_ordered_retirement(a, b, load):
    name = a.split()[0]
    assert source_before_completion(name, name)
    assert guaranteed_domain(name) is None
    proof = check(a, b, W, load)
    assert proof[0]["witnesses"][0]["successor"] == 2
    reject(a, b, load)
    reject(a, b, W.replace("(1)", "(2)"), load)
    reject(a, "s_cbranch_scc0 .skip", b, ".skip:", W, load)
    assert check(
        a, "s_cbranch_scc0 .other", b, W, "s_branch .ok", ".other:", DRAIN, ".ok:", load
    )
    reject(a, b, W, "ds_load_b32 " + ("v32" if a == M else "v9") + ", v1")
    reject(a, b, W, "ds_store_b32 v1, " + ("v32" if a == M else "v9"))
    reject(a, b, W, "ds_load_b32 " + ("v40" if a == M else "v11") + ", v1")
    reject(a, b, W, "ds_load_b32 " + ("v24" if a == M else "v4") + ", v1")


def test_cross_type_and_malformed():
    reject(U, X.replace("add", "sub"), W, L)
    reject(U, X.replace("v4", "v3"), W, L)
    reject(U, X.replace("v4", "v4.l"), W, L)
    reject(M, Y.replace("_f16", "_bf16"), W, R)
    reject(M, Y.replace("40:47", "35:42"), W, R)
    reject(M, Y.replace("24:31", "8:15"), W, R)
    reject(M, X, W, R)
    reject(U, Y, W, L)
    reject("s_mov_b32 exec_lo, 0", M, Y, W, R)
    reject(*(["v_mov_b32 v46, 0"] * 30), U, X, W, L)


def test_lookahead_moves_a_real_successor_in_authorized_scope_only():
    p = parse(source(U, DRAIN, L, X, "s_waitcnt lgkmcnt(0)", DRAIN))
    ids = list(range(1, len(p.code) - 1))
    loops = [dict(positions=ids)]
    args = dict(allowed=set(ids), scopes=[ids])
    _, q, z = next(lookahead.variants(p, loops, **args))
    assert [x.text for x in q.code[1:5]] == [U, X, DRAIN, L]
    edits = list(witness.variants(q, set(ids)))
    assert any(label.startswith("ordered_") for label, _, _ in edits)
    assert not list(
        lookahead.variants(p, loops, allowed=set(ids), scopes=[ids[:3], ids[3:]])
    )
