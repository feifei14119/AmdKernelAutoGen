"""Full frame and mandatory edge checks on a synthetic count-one parent."""

import pytest
from asm_opt_plugin.anchors import DrainGuard
from asm_opt_plugin.va_window import constraints
from asm_opt.actions import va_window
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_drain_join import synthetic

from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import witness
from asm_opt.test.test_causal_war import L, U, V, source
from asm_opt.test.test_va_window import S


def fixture():
    space = synthetic()
    space.cfg["va_window"] = True
    p = parse(source(U, V, DRAIN, S, L))
    ids = space.ids = list(range(len(p.code)))
    active = ids[1:-1]
    space.program = space.mapped.p = p
    space.allowed = set(active)
    space.scopes = [active]
    space.loops = [{"positions": active}]
    space.graph = space.mapped.graph = dependencies(p)
    space.mapped.steady = range(1, len(ids) - 1)
    space.mapped.doc = {"steps": [(1, len(ids) - 1)]}
    q, record = witness.replay(p, set(active), [3], [])
    space.controls["partial@fixture"] = (
        q,
        {"order": ids, "prefix_proof": {}, "witness": record},
        space.loops,
    )
    return space


def test_cold_and_semantic_guard():
    space = fixture()
    source = "partial@fixture"
    edges = [cls(3, 4, "Semantic", "same", origin="gemm") for cls in (Edge, DrainGuard)]
    assert list(constraints(space.controls[source][0], edges)) == edges[:1]
    parent = {
        "family": source,
        "order": space.ids,
        "id": "p",
        "cycles": 1,
        "confirmed": True,
    }
    tag, order, ref = next(va_window.proposals(space, [parent], {"rejected": []}))
    assert ref == "p"
    row = {"family": tag, "order": order}
    q, record = space.prove(row)
    cold = fixture()
    assert cold.prove(row) == (q, record)
    f = coordinates(order, record)
    f.verify(q, cold.controls[tag][2], cold.loops, cold.scopes)
    assert list(f.source) == record["va_window"]["order"]
    with pytest.raises(ValueError):
        list(va_window.variants(space, order, tag))
    space.cfg["va_window"] = False
    with pytest.raises(ValueError):
        list(va_window.variants(space, order, source))
