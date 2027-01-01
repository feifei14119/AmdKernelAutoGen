from dataclasses import asdict, replace

import pytest
from asm_opt.analysis import dependencies
from asm_opt.core import Edge
from asm_opt.depctr import MODE2
from asm_opt.frontend import parse
from asm_opt.micro.coordinates import Frame
from asm_opt_plugin.continuation import project
from asm_opt_plugin.fragments import guarded_edges, LDSGuard, restrict_lds


def test_store_guard_provenance_and_parent_coordinates():
    a, b = "ds_store_b32 v10, v11", "ds_load_b32 v12, v13"
    def program(x, y):
        return parse("\n".join([MODE2, x, y, "s_waitcnt lgkmcnt(0)", "s_endpgm"]))

    p = program(a, b)
    q = program(b, a)
    ids = [1, 2]
    l = [{"positions": ids}]
    e, = guarded_edges(p, dependencies(p), ids)
    assert type(e) is LDSGuard
    plain = Edge(**asdict(e))
    other = [plain, replace(e, distance=1), replace(e, origin="isa")]
    assert list(restrict_lds(p, [e], set())) == [e]
    assert list(restrict_lds(p, [e, *other], {(1, 2)})) == other
    frame = Frame.initial(5).apply([0, 2, 1, 3, 4])
    args = q, frame, set(ids), [ids], l, l
    _, _, projected = project(*args, [e])
    assert list(restrict_lds(q, projected, {(1, 2)})) == [e]
    with pytest.raises(ValueError, match="inverted mandatory"):
        project(*args, [e, plain])
