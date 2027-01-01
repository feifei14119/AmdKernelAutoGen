"""Independent non-matrix wait witnesses and hostile replays."""

import itertools
import json
from copy import deepcopy

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import duplex as d

A = "global_load_b32 v1, v50, s[2:3]"
B = "ds_load_b32 v2, v51"
C = "ds_load_b64 v[3:4], v52"
UA = "v_add_f32 v71, v1, v32"
UB = "v_xor_b32 v72, v2, v33"
UC = "v_mov_b32 v73, v3"
V = "s_waitcnt vmcnt(0)"
L = "s_waitcnt lgkmcnt(0)"
T = V + " lgkmcnt(0)"
S = "ds_store_b32 v40, v41"


def case(*ops):
    p = parse("\n".join((MODE2, *ops, DRAIN, "s_endpgm")))
    return p, [{"positions": list(range(1, len(p.code) - 1))}]


def change(p, i, j, edits=None):
    order = list(range(len(p.code)))
    order.insert(j, order.pop(i))
    return d._record(p, order, edits or {})


def test_two_field_merge_and_split():
    p, loops = case(A, B, C, V, L, UB, UA, UC)
    ys = list(d.variants(p, loops))
    assert len(ys) == 2
    expected = [[(4, V + " lgkmcnt(1)"), (7, L)], [(4, "s_waitcnt lgkmcnt(1)"), (6, T)]]
    for (_, q, r), want in zip(ys, expected, strict=True):
        assert q == d.replay(p, loops, json.loads(json.dumps(r)))
        assert [(x.id, x.text) for x in q.code if x.op == "s_waitcnt"] == want
        assert [x.text for x in q.code if x.op != "s_waitcnt"] == [
            x.text for x in p.code if x.op != "s_waitcnt"
        ]
    proof = ys[0][2]
    for key in ("parent", "policy", "edits", "order"):
        bad = deepcopy(proof)
        bad["duplex"][key] = []
        with pytest.raises(ValueError):
            d.replay(p, loops, bad)
    with pytest.raises(ValueError):
        d.replay(p, loops, proof, extra=[Edge(5, 6, "Semantic", "hard")])
    with pytest.raises(ValueError):
        d.replay(p, loops, proof, scopes=[[4, 5], [6, 7]])
    with pytest.raises(ValueError):
        d.replay(p, loops, proof, allowed={5, 6, 7})


def test_explicit_combined_wait_moves_past_dependent_counter_issue():
    p, l = case(A, B, T, DRAIN, C, UA, L, UB, UC)
    _, q, proof = next(d.variants(p, l))
    assert q.code[5].text == V + " lgkmcnt(1)"
    assert q.code[8].text == L
    assert d.replay(p, l, proof) == q
    with pytest.raises(ValueError):
        d.replay(p, l, change(p, 3, 6))
    p, l = case(A, B, T, DRAIN, C, UA, UB, L, UC)
    with pytest.raises(ValueError):
        d.replay(p, l, change(p, 3, 5, {3: (0, 2)}))


@pytest.mark.parametrize(
    "x",
    [
        UA,
        "v_mov_b32 v1, 0",
        "s_mov_b32 s3, 1",
        "v_mov_b32 v50, 0",
        "ds_store_b32 v32, v1",
        "ds_load_b32 v1, v55",
        "global_load_b32 v50, v55, s[4:5]",
    ],
)
def test_raw_waw_war_and_cross_queue(x):
    p, l = case(A, V, x, T)
    with pytest.raises(ValueError, match="pending conflict"):
        d.replay(p, l, change(p, 2, 3))


@pytest.mark.parametrize(
    "boundary",
    [
        "s_barrier",
        "s_waitcnt 0",
        "s_load_b32 s12, s[6:7], 0",
        "s_mov_b32 exec_lo, -1",
        "s_branch .join",
        ".join:",
        "s_clause 1\n" + A + "\n" + A.replace("v1,", "v4,"),
    ],
)
def test_boundaries(boundary):
    p, l = case(
        A,
        V,
        boundary,
        "s_mov_b32 s20, 0",
        UA,
        *([".join:"] if boundary.startswith("s_branch") else []),
    )
    with pytest.raises(ValueError):
        d.replay(p, l, change(p, 2, 3))


def test_store_visibility_and_operand_lifetime():
    p, l = case(S, L, A, V, UA, B, L, UB)
    d.replay(p, l, change(p, 2, 3))
    for x in (S, B, "v_mov_b32 v41, 0", "v_mov_b32 v40, 0"):
        p, l = case(S, L, x, L)
        with pytest.raises(ValueError):
            d.replay(p, l, change(p, 2, 3))
    p, l = case(B, L, S, L)
    with pytest.raises(ValueError):
        d.replay(p, l, change(p, 2, 3))


def test_join_and_loop_do_not_borrow_a_shorter_history():
    p, l = case(A, "s_cbranch_scc0 .join", A.replace("v1,", "v5,"), ".join:", V, UA)
    with pytest.raises(ValueError):
        d.replay(p, l, change(p, 4, 5))
    p, l = case(A, ".loop:", V, UA, DRAIN, A, "s_cbranch_scc1 .loop")
    with pytest.raises(ValueError):
        d.replay(p, l, change(p, 2, 3))
    p, l = case(A, V, "s_mov_b32 s10, 1", UA)
    with pytest.raises(ValueError, match="open queue"):
        d.replay(p, l, change(p, 2, 3, {2: (1, 63)}), allowed={2, 3})
    with pytest.raises(ValueError):
        d.replay(p, l + [{"positions": [2]}], change(p, 2, 3))


def test_tiny_exact_oracle_for_both_counters():
    # 2 loads each, two original waits, all 24 possible demand orders.
    # Independently enumerate every split into two prefix checkpoints.
    for use in itertools.permutations(range(4)):
        loads = [A, A.replace("v1,", "v4,"), B, C.replace("v[3:4]", "v[6:7]")]
        consume = [UA, UA.replace("v1,", "v4,"), UB, UC.replace("v3", "v6")]
        p, _l = case(*loads, V, L, *[consume[i] for i in use])
        for w in ((1, 1), (1, 0), (0, 1)):
            seq, fix = d.plan(p, range(1, 11), ((), ()), w)
            done = [0, 0]
            cost = 0
            for i in seq:
                if i in (5, 6):
                    for j, n in enumerate(fix.get(i, d.fields(p.code[i]))):
                        done[j] = max(done[j], 2 - n)
                elif i > 6:
                    operand = use[i - 7]
                    assert done[operand // 2] > operand % 2
                    cost += sum(x * y for x, y in zip(w, done))
            brute = min(
                k
                * sum(
                    w[j] * max([0] + [1 + i % 2 for i in use[:k] if i // 2 == j])
                    for j in range(2)
                )
                + (4 - k) * 2 * sum(w)
                for k in range(5)
            )
            assert cost == brute


def test_encoded_mixed_wait_and_branch_identity():
    def pc(i, word, op="other"):
        return {"id": i, "encoding": word, "pc": 4 * i, "asm": op}

    base = {
        "metadata": "x",
        "pcs": [
            pc(0, "BF8903F7"),
            pc(1, "BF89FC07"),
            pc(2, "BFA0FFFD", "s_branch 65533"),
        ],
    }
    built = deepcopy(base)
    built["pcs"][0]["encoding"] = "BF890017"
    proof = {"duplex": {"order": [0, 1, 2], "edits": [[0, [0, 63], [0, 1]]]}}
    d.check_binary(base, built, proof)
    for i in range(3):
        bad = deepcopy(built)
        bad["pcs"][i]["encoding"] = "BFA0FFFE"
        with pytest.raises(ValueError):
            d.check_binary(base, bad, proof)
    with pytest.raises(ValueError):
        d.check_binary(base, dict(built, metadata="y"), proof)
