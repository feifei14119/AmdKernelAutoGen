"""A later overwrite can pin more than one input of a vector operation."""

from copy import deepcopy

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2, validate
from asm_opt.frontend import parse
from asm_opt.micro import bridge, generations, shelter


def program(first, second, wait):
    body = [
        first,
        second,
        wait,
        "v_add_f32 v9, v5, v6",
        DRAIN,
        "ds_load_b32 v8, v0",
        "s_waitcnt lgkmcnt(0)",
        first,
        second,
        wait,
    ]
    p = parse("\n".join([MODE2, *body, "s_endpgm", ".amdhsa_next_free_vgpr 12"]))
    return p, [dict(positions=list(range(1, 8)))]


@pytest.mark.parametrize(
    "loads",
    [
        ("ds_load_b32 v5, v0", "ds_load_b32 v6, v1", "s_waitcnt lgkmcnt(0)"),
        (
            "global_load_b32 v5, v0, s[2:3]",
            "global_load_b32 v6, v1, s[4:5]",
            "s_waitcnt vmcnt(0)",
        ),
    ],
)
def test_complete_input_or_no_credit(loads):
    p, loops = program(*loads)
    _, segments = generations.ranges(p, loops, None, (), include_fences=True)
    assert not list(bridge.variants(p, loops, shelter=True, fixed_only=True))
    assert not list(bridge.variants(p, loops, shelter=True, rotation=True))
    children = list(bridge.variants(p, loops, shelter=True))
    assert children
    for tag, child, proof in children:
        assert "_cover_" in tag
        runs = proof["allocation"]["batch"]
        assert {item["lo"] for item in runs} == {5, 6}
        assert proof["depctr"]["merged_order"].index(4) > proof["depctr"][
            "merged_order"
        ].index(5)
        assert child.code[8:] == p.code[8:]
        validate(child, mandatory=True)
        for change in (dict(target=9), dict(sites=[1]), dict(target=runs[1]["target"])):
            bad = deepcopy(runs)
            bad[0].update(change)
            with pytest.raises(ValueError):
                shelter.prove(p, loops, segments, bad)
    assert not list(
        bridge.variants(
            p, loops, shelter=True, extra=[Edge(4, 5, "Semantic", "anchor")]
        )
    )
    assert not list(
        bridge.variants(p, loops, shelter=True, scopes=[[1, 2, 3, 4], [5, 6, 7]])
    )


def test_capacity_is_atomic():
    group = frozenset({(5, 1, (1, 4)), (6, 1, (2, 4))})
    assert not shelter.assign([group], {12}, False)
    assert not shelter.assign([group], {12, 13}, True)
    assert len(shelter.assign([group], {12, 13}, False)) == 2
