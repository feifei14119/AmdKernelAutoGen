from dataclasses import replace

from asm_opt.analysis import cfg, liveness
from asm_opt.frontend import parse
from asm_opt.micro.loan import _sources
from asm_opt.micro.tiered import _decode


def test_no_stale_registers_or_paths():
    p = parse("v_mov_b32 v2, v0\nv_mov_b32 v3, v2\ns_endpgm")
    succ, _ = cfg(p)
    code = list(p.code)

    def origins():
        return _sources(tuple(code), tuple(tuple(succ[i]) for i in range(len(code))))

    live = liveness(code, succ)
    assert origins()
    live[1].clear()
    assert "v2" in liveness(code, succ)[1]
    succ[0][:] = [2]
    assert not origins()
    code[1] = replace(code[1], reads=("v7",))
    assert liveness(code, succ)[1] == ["v7"]
    assert "v7" not in liveness(code, succ)[0]
    succ[0][:] = [1]
    assert not origins()
    assert "v7" in liveness(code, succ)[0]
    code[0] = replace(code[0], writes=("v7",))
    assert origins()


def test_dynamic_instruction_identity():
    op = "s_cbranch_scc0 .done"
    assert _decode(op, True, 2).taken
    assert not _decode(op, False, 2).taken
    assert _decode(op, True, 0).dep_mode == 0
    assert _decode(op, True, 2).dep_mode == 2
