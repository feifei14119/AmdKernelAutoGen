"""Control-flow and counter safety of the per-fragment scheduling adapter."""
import pytest

from S3_asm.test.test_fragment import inputs
from S3_asm.annotations import export
from S3_asm.fragment import render
from S3_asm.predict import stream
from S3_asm.static_search import StaticPaths
from asm_opt.frontend import parse
from asm_opt_plugin.l2.plugin import diagnose
from asm_opt_plugin.mapping import mapping_for
from asm_opt_plugin.semantics import check


@pytest.mark.parametrize("a,b,side", [
    ([3, 2], [2, 1], ""), ([2, 2], [2], "A"), ([2], [2, 2], "B"),
])
def test_fragment_contract(a, b, side):
    base = inputs(a, b, side)
    base.pipe["tiles"] = 20
    p = parse(render(base, "s"))
    doc = export(base, p, p)
    m = mapping_for(p, base, doc)
    ids = list(range(len(p.code)))
    steps = check(m, ids)
    assert {x["tail"] for x in steps} == set(range(m.period))
    loop, = StaticPaths(m, ids).loops()
    assert loop["wmma_per_tile"] == 2*len(a)*len(b)
    assert len(stream(p, loop, base.bk)) == len(m.steady)
    events = [dict(id=i, issue=j, stall=0, duration=1, text=p.code[i].text)
              for j, (_, i) in enumerate(m.walk(20, ids))]
    trace = dict(unit="ATT ticks", waves=[dict(events=events, wave=0)])
    assert len(diagnose(m, trace, ids)["samples"]) == 11
    events.pop(10)
    with pytest.raises(ValueError, match="unmatched dynamic ISA path"):
        diagnose(m, trace, ids)
    for i in [m.steady.start, m.steady.stop, next(
        j for j in m.steady if j > m.steady.start and p.code[j].op == "s_waitcnt"
    )]:
        order = ids.copy()
        order[i-1], order[i] = order[i], order[i-1]
        if i < m.steady.stop and i > m.steady.start and not side:
            # An independent accumulation may sink across the internal VM wait.
            assert p.code[i-1].kind == "wmma"
            assert check(m, order) == steps
        else:
            with pytest.raises(ValueError):
                check(m, order)
    with pytest.raises(ValueError, match="binding drift"):
        mapping_for(parse(p.source.replace("s_waitcnt vmcnt(0)", "s_waitcnt vmcnt(1)", 1)), base, doc)


def test_opcode_is_bound_to_frozen_pipeline():
    # Exercise the shared register ABI at the contract layer only. This is
    # not a BF16 numerical generator or a hardware validation.
    from asm_opt.core import digest

    base = inputs([2], [2])
    base.pipe["tiles"] = 20
    original = parse(render(base, "s"))
    source = original.source.replace("_f16 ", "_bf16 ")
    program = parse(source)
    with pytest.raises(ValueError, match="matrix opcode drift"):
        export(base, program, program)
    base.pipe["instruction"] = "v_wmma_f32_16x16x16_bf16"
    doc = export(base, program, program)
    m = mapping_for(program, base, doc)
    assert m.check(list(range(len(program.code))))
    base.pipe["instruction"] = "v_wmma_f32_16x16x16_f16"
    doc["design"] = digest(base.pipe)
    with pytest.raises(ValueError, match="matrix opcode drift"):
        mapping_for(program, base, doc)
