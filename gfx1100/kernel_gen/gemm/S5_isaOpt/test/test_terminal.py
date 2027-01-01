"""The last counted step is isolated on every exit, including a shared end."""

from types import SimpleNamespace

import pytest
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.isa import FP16_WMMA as WM
from asm_opt.micro import bridge
from asm_opt_plugin import terminal


def instance():
    w = f"{WM} v[16:23], v[0:7], v[8:15], v[16:23]"
    body = [
        MODE2,
        "s_cbranch_scc1 .La",
        "s_nop 0",
        "s_cbranch_scc1 .Lb",
        "s_nop 0",
        ".La:",
        "ds_load_b32 v41, v40",
        "s_waitcnt lgkmcnt(0)",
        w,
        DRAIN,
        "s_branch .Ldone",
        ".Lb:",
        "ds_load_b32 v41, v40",
        "s_waitcnt lgkmcnt(0)",
        w,
        DRAIN,
        ".Ldone:",
        "s_endpgm",
    ]
    p = parse("\n".join(body))
    doc = {
        "attributes": {
            "clock": {"stop": p.labels[".Ldone"]},
            "exits": [p.labels[".La"], p.labels[".Lb"]],
        },
        "steps": [[2, 4], [4, 5]],
    }
    m = SimpleNamespace(
        p=p,
        steady=range(2, 5),
        period=2,
        doc=doc,
        opcode=WM,
        wmma_per_tile=1,
        ops=[dict(cell=0, sub=0) if x.op == WM else None for x in p.code],
    )
    return m, p, body


def test_terminal_motion():
    m, p, body = instance()
    paths, allowed, scopes = terminal.domain(m, p)
    assert len(paths) == 2
    options = list(
        bridge.variants(
            p, paths, allowed=allowed, scopes=scopes, fixed_only=True, fifo=True
        )
    )
    assert options
    for name, child, change in options:
        terminal.certify(m, p, child, change)
        assert p.code[:5] == child.code[:5]
        assert p.code[-1] == child.code[-1]
        seq = change["depctr"]["merged_order"]
        seq[5], seq[10] = seq[10], seq[5]
        with pytest.raises(ValueError):
            terminal.certify(m, p, child, change)
    with pytest.raises(ValueError):
        terminal.domain(m, parse("\n".join(body).replace("v41", "v42")))
    inserted = parse("\n".join(body[:2] + ["s_waitcnt vmcnt(0)"] + body[2:]))
    shifted, live, _ = terminal.domain(m, inserted)
    assert live == {x + 1 for x in allowed}
    assert [len(a["positions"]) for a in paths] == [
        len(a["positions"]) for a in shifted
    ]
