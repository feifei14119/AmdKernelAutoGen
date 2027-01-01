"""Non-matrix examples for advancing a dependent consumer, never a wait."""

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, validate, war_proof
from asm_opt.frontend import parse
from asm_opt.micro import anchors, lead, witness
from asm_opt.test.test_causal_war import source

U = "v_add_nc_u32 v9, v3, v7"
V = "v_xor_b32 v8, v9, v5"
LOAD = "ds_load_b32 v3, v2"
WAIT = "s_waitcnt lgkmcnt(0)"


def setup(*rows):
    p = parse(source(*rows))
    validate(p, mandatory=True)
    return p, [{"positions": list(range(1, len(rows) + 1))}]


def test_advance_before_one_of_two_drains():
    p, loops = setup(
        U,
        DRAIN,
        LOAD,
        WAIT,
        V,
        "v_sub_nc_u32 v10, v6, v7",
        DRAIN,
        "ds_load_b32 v6, v2",
        WAIT,
    )
    assert not lead.sites(p, loops)
    _, q, z = next(lead.variants(p, loops))
    assert not z["depctr"]["fifo"] and not war_proof(q)
    assert [x.text for x in q.code[1:6]] == [U, V, DRAIN, LOAD, WAIT]
    assert q.source == anchors.replay(p, loops, z).source
    with pytest.raises(ValueError):
        witness.replay(q, range(1, len(q.code) - 1), [3, 7], [])
    ((mode, partial, subset),) = witness.variants(q, range(1, len(q.code) - 1))
    assert mode == "subset" and subset["changed"] == [3]
    sites = lead.sites(q, loops)
    assert sites == [3]
    label, r, proof = next(witness.variants(q, sites))
    assert label == "simple" and proof["readers"] == war_proof(r)
    assert partial == r and subset == proof
    assert r.code[7].text == DRAIN
    assert not list(lead.variants(r, loops))


@pytest.mark.parametrize(
    "rows",
    [
        (U, DRAIN, LOAD, WAIT, V.replace("v5", "v3")),
        (U, DRAIN, LOAD, WAIT, "v_mov_b32 v9, v0", V),
        (U, DRAIN, LOAD, "ds_load_b32 v5, v2", WAIT, V),
        ("ds_load_b32 v5, v2", U, DRAIN, LOAD, WAIT, V),
        (U, DRAIN, LOAD, WAIT, "s_branch .next", ".next:", V),
        (U, "v_add_nc_u32 v6, v3, v11", DRAIN, LOAD, WAIT, V),
        (U, DRAIN, LOAD, WAIT, "s_delay_alu 0", V),
    ],
)
def test_refuse_incomplete_or_blocked(rows):
    p, loops = setup(*rows)
    assert not list(lead.variants(p, loops))


def test_scope_and_operator_obligations():
    p, loops = setup(U, DRAIN, LOAD, WAIT, V)
    assert not list(lead.variants(p, loops, extra=[Edge(3, 5, "Semantic", "required")]))
    assert not list(lead.variants(p, loops, scopes=[[1, 2, 3], [4, 5]]))
    assert not list(lead.variants(p, loops, allowed={1, 2, 3, 4}))
    with pytest.raises(ValueError):
        list(lead.variants(p, loops, extra=[Edge(5, 1, "Semantic", "invalid")]))


def test_reuse_and_batching_are_not_proofs():
    p, loops = setup(U, DRAIN, LOAD, WAIT, V.replace("v_xor_b32", "v_add_f32"))
    _, q, _ = next(lead.variants(p, loops))
    assert lead.sites(q, loops) == [3]
    assert not list(witness.variants(q, lead.sites(q, loops)))
    p, loops = setup(
        U,
        DRAIN,
        LOAD,
        U.replace("v9", "v10").replace("v3", "v4"),
        DRAIN,
        LOAD.replace("v3", "v4"),
        WAIT,
        V,
        V.replace("v9", "v10").replace("v8", "v11"),
    )
    proposals = list(lead.variants(p, loops))
    assert len(proposals) >= 3
    for _, q, z in proposals:
        sites = lead.sites(q, loops)
        assert len(sites) == 2
        _, child, _proof = next(witness.variants(q, sites))
        assert len(war_proof(child)) == 2


def test_witness_replay_returns_full_fresh_war_evidence(monkeypatch):
    from asm_opt import depctr

    p, _ = setup(U, V, DRAIN, LOAD, WAIT)
    calls = []
    def record(program, **kw):
        calls.append(program)
        return war_proof(program, **kw)
    monkeypatch.setattr(depctr, "war_proof", record)
    q, edit = witness.replay(p, {3}, [3], [])
    assert calls == [p, q]
    assert q == parse(q.source)
    assert edit["readers"] == war_proof(q)
    with pytest.raises(ValueError):
        witness.replay(p, set(), [3], [])
