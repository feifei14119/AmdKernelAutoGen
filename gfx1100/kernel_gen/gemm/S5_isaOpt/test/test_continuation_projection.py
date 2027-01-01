import pytest
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN
from asm_opt.frontend import parse
from asm_opt.test.test_causal_war import source, U, V, L
from asm_opt.actions.continuation import coordinates
from asm_opt_plugin.continuation import project
from asm_opt_plugin.anchors import DrainGuard


def test_nested_control_parent_and_mandatory_edges():
    order = [0, 2, 1, 3, 4, 5]
    proof = dict(prefix_proof=dict(guards=[2]), witness=dict(inserted=[4]))
    f = coordinates(order, proof)
    assert f.source == (0, 2, None, 1, None, 3, 4, 5)
    q = parse(source(U, DRAIN, V, DRAIN, DRAIN, L))
    paths = [dict(positions=list(range(1, 7)))]
    args = q, f, {1, 2, 3, 4}, [[1, 2, 3, 4]], paths, [dict(positions=[1, 2, 3, 4])]
    with pytest.raises(ValueError, match="inverted mandatory"):
        project(*args, [Edge(1, 2, "Semantic", "fixed", origin="gemm")])
    active, scopes, edges = project(
        *args, [DrainGuard(1, 2, "Semantic", "guard", origin="gemm")]
    )
    assert (edges[0].src, edges[0].dst) == (1, 3)
    assert active == set(range(1, 7)) and scopes == [list(range(1, 7))]


def test_terminal_after_polish_tracks_relative_source_and_scope():
    edit = dict(depctr=dict(merged_order=[0, 1, 3, 2], moves={}, limits={}))
    step = dict(prefix_proof=dict(guards=[1]), polish=edit)
    f = coordinates([0, 1, 2], dict(prefix_proof=step, terminal={}))
    assert f.source == (0, None, 2, 1)
    assert f.owner == (0, 1, 1, 2)
    with pytest.raises(ValueError, match="invalid release stream"):
        coordinates([0, 1, 2], dict(step, polish=dict(
            depctr=dict(merged_order=[0, 1, 1, 2], moves={}, limits={})
        )))
