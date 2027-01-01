from copy import deepcopy
import pytest
from asm_opt.core import Edge
from asm_opt.actions import gap_cover as gap
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_edge_lead_paths import case


def test_cold_projection_and_replay():
    s = case()
    s.cfg["gap_cover"] = True
    ((tag, order, parent),) = gap.proposals(s, [], dict(rejected=[]))
    assert parent == "asm"
    row = dict(family=tag, order=order)
    child, proof = s.prove(row)
    s.controls.clear()
    assert s.prove(row) == (child, proof)
    frame = coordinates(order, proof)
    frame.verify(child, s.loops, s.loops, s.scopes)
    assert list(frame.source)[4:6] == [5, 4]
    with pytest.raises(ValueError):
        list(gap.variants(s, order, tag))
    p, _, loops, kw = gap._context(s, order, "asm")
    bad = deepcopy(proof["gap_cover"])
    bad["before"][0] += 1
    with pytest.raises(ValueError):
        gap._check(s, gap.proposal_model(s), p, child, loops, kw, bad)
    s.controls.clear()
    s.cfg["gap_cover"] = False
    with pytest.raises(ValueError):
        s.prove(row)


def test_projected_hard_edge_remains_mandatory():
    s = case()
    s.cfg["gap_cover"] = True
    s.graph["edges"] = [
        *s.graph["edges"],
        Edge(4, 5, "Semantic", "mandatory", origin="gemm"),
    ]
    assert not list(gap.variants(s, s.ids, "asm"))
