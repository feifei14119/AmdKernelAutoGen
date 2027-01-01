"""Projection from certified request edits back into plugin coordinates."""

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt_plugin.generations import reindex_after_waits, WaitGuard
import pytest


def test_guard_projection_keeps_step_and_edge_identity():
    p = parse(
        "\n".join(
            [
                MODE2,
                "ds_load_b32 v1, v20",
                "ds_load_b32 v2, v21",
                "s_waitcnt lgkmcnt(1)",
                "s_waitcnt lgkmcnt(0)",
                "v_add_f32 v30, v1, v25",
                DRAIN,
                "s_endpgm",
            ]
        )
    )
    proof = dict(ladder={}, guards=[3])
    order = [0, 2, 1, 3, 4, 5, 6]
    allowed = set(range(1, 6))
    scopes = [[1, 2], [3, 4, 5]]
    edges = [
        Edge(1, 4, "Semantic", "binding"),
        WaitGuard(3, 4, "Semantic", "wait", origin="gemm"),
    ]

    def project(change=proof, groups=scopes):
        return reindex_after_waits(p, order, change, allowed, groups, edges)

    lifted, phases, constraints = project()
    assert lifted == set(range(1, 7))
    assert phases == [[1, 2], [3, 4, 5, 6]]
    assert [(e.src, e.dst) for e in constraints] == [(2, 5), (4, 5)]
    assert type(constraints[1]) is WaitGuard
    with pytest.raises(ValueError):
        project(groups=[[1], [2, 3, 4, 5]])
    for bad in [
        dict(proof, guards=[1]),
        dict(proof, guards=[3, 3]),
        dict(proof, depctr={}),
        dict(proof, guards=[6]),
    ]:
        with pytest.raises(ValueError):
            project(bad)
