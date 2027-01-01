import pytest

from asm_opt.frontend import parse
from asm_opt.isa import resource
from gpu_sim.isa import decode


@pytest.mark.parametrize("sign", ("u", "i"))
@pytest.mark.parametrize("cond", ("eq", "lg", "gt", "ge", "lt", "le"))
def test_scc_compare_signs(cond, sign):
    text = f"s_cmp_{cond}_{sign}32 s6, s8"
    cmp, use, unknown = parse(
        text + "\ns_cselect_b32 s4, s5, s2\ns_cmp_bad_u32 s6, s8"
    ).code
    inst = decode(text)
    assert cmp.fixed and resource(cmp) == inst.unit == "scalar"
    assert cmp.writes == inst.write == ("scc",) and "scc" in use.reads
    assert set(cmp.reads) == set(inst.read) == {"s6", "s8"}
    assert resource(unknown) is None
