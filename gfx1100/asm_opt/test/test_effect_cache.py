"""The cache never owns mutable operand sets, control positions or paths."""

import pytest
from asm_opt import depctr
from asm_opt.frontend import parse
from asm_opt.isa import registers


def test_register_isolation():
    text = "v_add_f32 v4, v5, v6"
    registers(text).clear()
    assert registers(text) == {"v4", "v5", "v6"}


def test_uniformity_is_per_program():
    op = "v_exp_f32"
    text = op + " v7, v8"
    assert depctr._effect(op, text, True)[-1]
    assert not depctr._effect(op, text, False)[-1]
    assert depctr._effect(op, text, True)[-1]
    p = parse(f"{depctr.MODE2}\n{text}\n{depctr.DRAIN}\ns_endpgm")
    depctr.validate(p)
    with pytest.raises(ValueError, match="moved control"):
        depctr.validate(p, [0, 2, 1, 3])


def test_located_macro_isolation():
    body = ".macro M n\nv_add_f32 v4, v5, v[\\n]\n.endm\nM 6\nM 7\n"
    base = parse(body)
    other = parse(body.replace("M 6", "M 8"))
    assert "v6" in base.code[0].reads and "v8" in other.code[0].reads
    assert base.code[0].stack != base.code[1].stack
    assert parse("\n" + body).code[0].line == base.code[0].line + 1
    assert parse(body).code == base.code
    src = "s_nop 0\nv_mov_b32 v13, v6\n"
    assert parse(src).code[1].dep_mode is None
    assert parse(src.replace("s_nop 0", depctr.MODE2)).code[1].dep_mode == 2
    with pytest.raises(ValueError):
        parse(src + depctr.MODE2)
