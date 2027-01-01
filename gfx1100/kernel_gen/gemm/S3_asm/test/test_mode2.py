import pytest
from S3_asm.mode2 import prepare
from asm_opt.depctr import validate, DRAIN
from asm_opt.frontend import parse


def test_draft():
    src = "example:\nv_add_f32 v4, v3, v5\nds_load_b32 v7, v4\ns_endpgm\n"
    fixed = prepare(src, "example")
    assert DRAIN in fixed and prepare(fixed) == fixed
    validate(parse(fixed), mandatory=True)
    for text in (src + src, fixed):
        with pytest.raises(ValueError):
            prepare(text, "example")
