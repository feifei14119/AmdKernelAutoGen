"""Variable wait counts, no matrix operations or historical schedules."""

import itertools
import json
from copy import deepcopy

import pytest
from asm_opt.core import Edge
from asm_opt.micro import demand_wait as dw, duplex
from asm_opt.test.test_duplex import A, B, C, UA, UB, UC, T, L, V, case
from gpu_sim.fast import Model
from gpu_sim.profile import load


def sample(*ops):
    p, loops = case(*ops)
    ids = loops[0]["positions"]
    cfg = dict(allowed=set(ids), scopes=[ids], extra=())
    model = Model(load(), cache="DRAM")
    return p, loops, cfg, list(dw.variants(p, loops, model, **cfg))


def test_insert_mixed_and_cold():
    p, loops, kw, rows = sample(A, B, C, T, UB, UA, UC)
    assert [len(z["sites"]) for n, q, z in rows] == [1, 2]
    for n, q, z in rows:
        assert dw.replay(p, loops, json.loads(json.dumps(z)), **kw) == q
        assert [x.text for x in q.code if x.op != "s_waitcnt"] == [
            x.text for x in p.code if x.op != "s_waitcnt"
        ]
        assert all(x.text != "s_waitcnt vmcnt(62)" for x in q.code)
    _, q, z = rows[-1]
    assert [x.text for x in q.code if x.op == "s_waitcnt"] == [
        "s_waitcnt lgkmcnt(1)",
        V,
        L,
    ]
    for change in (
        dict(parent="x"),
        dict(sites=z["sites"] * 2),
        dict(sites=[1000]),
        dict(sites=[True]),
    ):
        with pytest.raises(ValueError):
            dw.replay(p, loops, z | change, **kw)
    with pytest.raises(ValueError):
        dw.replay(p, loops, z, **(kw | dict(extra=[Edge(4, 5, "Semantic", "hard")])))
    with pytest.raises(ValueError):
        dw.replay(p, loops, z, **(kw | dict(allowed=kw["allowed"] - {1})))
    with pytest.raises(ValueError):
        dw.replay(p, loops, z, **(kw | dict(scopes=[[1, 2, 3, 4], [5, 6, 7]])))
    bad = deepcopy(z)
    bad["schedule"]["duplex"]["order"].reverse()
    with pytest.raises(ValueError):
        dw.replay(p, loops, bad, **kw)


def test_no_scope_or_queue_leak_at_barrier():
    p, loops, kw, rows = sample(A, B, T, "s_barrier", UB, UA)
    assert not rows
    p, loops, kw, rows = sample(A, B, C, T, UB, "s_barrier", UA, UC)
    _, child, edit = rows[0]
    # Complete both queues before barrier, including the unused VM value.
    assert (
        child.code[
            next(i for i, x in enumerate(child.code) if x.op == "s_barrier") - 1
        ].text
        == T
    )
    assert not list(
        dw.variants(p, loops, Model(load(), cache="DRAM"), allowed=set(), scopes=[])
    )


def test_variable_slot_oracle():
    # Two FIFO queues, four loads, all first-use permutations. Enumerate
    # all partitions with bounded extra waits, independent of the DP.
    reads = [A, A.replace("v1,", "v4,"), B, C.replace("v[3:4]", "v[6:7]")]
    use = [UA, UA.replace("v1,", "v4,"), UB, UC.replace("v3", "v6")]
    for perm in itertools.permutations(range(4)):
        p, _ = case(*reads, T, *(use[i] for i in perm))
        for caps in [(2, 3, 1, 2), (10, 10, 10, 10)]:
            choices = dw._routes(p, range(1, 10), ((), ()), dict(enumerate(caps, 1)))
            due = [
                min(perm.index(j) for j in range(i, i // 2 * 2 + 2)) for i in range(4)
            ]
            costs = {}
            for mask in range(8):
                splits = [0] + [k + 1 for k in range(3) if mask & 1 << k]
                cost = sum(
                    max(0, min(t, c) - max(k for k in splits if k <= t))
                    for c, t in zip(caps, due)
                )
                n = len(splits) - 1
                costs[n] = min(cost, costs.get(n, 100))
            best = {0: costs[0]}
            for k in range(1, 4):
                if costs[k] < min(best.values()):
                    best[k] = costs[k]
            assert {k: v[0] for k, v in choices.items()} == (
                best if len(best) > 1 else {}
            )


def test_intermediate_and_final_binary():
    p, loops, kw, rows = sample(B, C, L, UB, UC)
    _, q, edit = rows[0]

    def binary(p, seq):
        def word(x):
            pair = duplex.fields(x)
            if pair:
                return f"{0xBF890007|pair[0]<<10|pair[1]<<4:08X}"
            return x.text

        return dict(
            metadata="m",
            pcs=[
                dict(id=i, encoding=word(x), pc=4 * j, asm=x.text)
                for j, (x, i) in enumerate(zip(p.code, seq, strict=True))
            ],
        )

    neutral = dw.expand(p, loops, edit["sites"], **kw)[0]
    stages = [
        binary(p, list(range(len(p.code)))),
        binary(neutral, dw.insertion_order(p, edit)),
        binary(q, edit["schedule"]["duplex"]["order"]),
    ]
    dw.check_binary(*stages, edit)
    for k in (1, 2):
        for i in range(len(stages[k]["pcs"])):
            bad = deepcopy(stages)
            bad[k]["pcs"][i]["encoding"] = "00000000"
            with pytest.raises(ValueError):
                dw.check_binary(*bad, edit)
