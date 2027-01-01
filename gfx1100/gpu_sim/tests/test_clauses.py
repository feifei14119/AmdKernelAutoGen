import pytest

from gpu_sim import create_state, steady_state
from gpu_sim.fast import Model
from gpu_sim.isa import decode, parse
from gpu_sim.profile import load

A = "global_load_b128 v[4:7], v0, s[4:5]"
B = "global_load_b32 v8, v0, s[4:5] offset:16"


def test_clause_issue():
    code = parse(f"s_clause 0x1\n{A}\n{B}\ns_waitcnt vmcnt(0)")
    assert [x.pc for x in code] == [0, 4, 12, 20]
    p = load()
    model = Model(p)
    state = create_state(p)
    for x in code:
        model.compile(x)
        state.step(x)
    result = state.steady_state()
    assert result == steady_state(code, p, detail=True)
    assert any("uncalibrated" in msg for msg in result["warnings"])
    x = decode("s_min_u32 s7, s8, 256")
    assert x.size == 8 and x.write == ("s7", "scc")


@pytest.mark.parametrize("arg", ["0", "-1", "63", "257", "s0", "2"])
def test_bad_length(arg):
    with pytest.raises(ValueError):
        parse(f"s_clause {arg}\n{A}\n{B}")


@pytest.mark.parametrize("member", [
    A, "s_nop 0", "s_waitcnt vmcnt(0)", "s_barrier", "ds_load_b32 v1, v2",
    "label:\n"+B, ".align 8\n"+B, B+" glc", B.replace("v0", "v4"), B.replace("v8", "v0"),
])
def test_bad_member(member):
    with pytest.raises(ValueError):
        parse(f"s_clause 1\n{A}\n{member}")


def test_incomplete_prefix():
    state = create_state(load())
    state.step("s_clause 1")
    state.step(A)
    with pytest.raises(ValueError, match="truncated"):
        state.finish()
    state.step(B)
    state.finish()
