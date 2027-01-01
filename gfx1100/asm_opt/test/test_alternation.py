"""Use ordinary VALU, different memory spaces and separated definitions."""

from copy import deepcopy

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import alternation as alt
from asm_opt.micro import anchors
from asm_opt.micro import generations as g

DS = "ds_load_b32 v5, v0"
VM = "global_load_b32 v5, v1, s[2:3]"
READ = "v_mov_b32 v8, v5"
USE = "v_mul_f32 v6, v5, v9"
WAIT = "s_waitcnt lgkmcnt(0)"
BODY = [READ, DRAIN, DS, WAIT, USE, DRAIN]


def make(body, *, tail=(), count=10):
    lines = [
        MODE2,
        *body,
        *tail,
        "s_endpgm",
        f".amdhsa_next_free_vgpr {count}",
        ".amdgpu_metadata",
        f"    .vgpr_count: {count}",
        ".end_amdgpu_metadata",
    ]
    p = parse("\n".join(lines))
    active = list(range(1, len(body) + 1))
    return (
        p,
        [{"positions": active}],
        {"allowed": set(active), "scopes": [active], "extra": ()},
    )


def test_advance_and_inversion():
    p, loops, args = make(BODY)
    name, q, change = next(alt.variants(p, loops, **args))
    assert name == "alternate_next_advance"
    assert q.code[1].op == "ds_load_b32" and q.code[2].text == READ
    assert anchors.replay(p, loops, change, **args).source == q.source
    for key, value in [("sites", [3]), ("target", 1), ("target", 5), ("width", 2)]:
        bad = deepcopy(change)
        bad["allocation"]["batch"][0][key] = value
        with pytest.raises(ValueError):
            anchors.replay(p, loops, bad, **args)
    args["extra"] = [Edge(1, 3, "Semantic", "contract")]
    with pytest.raises(ValueError, match="operator edge"):
        anchors.replay(p, loops, change, **args)
    assert not list(alt.variants(p, loops, **args))


def test_escape_or_mask():
    for body, tail in [(BODY, [READ, DRAIN]), (["s_mov_b32 exec_lo, 0", *BODY], [])]:
        p, loops, args = make(body, tail=tail)
        assert not list(alt.variants(p, loops, **args))
    p, loops, args = make(BODY)
    args["scopes"] = [[1, 2, 3], [4, 5, 6]]
    assert not list(alt.variants(p, loops, **args))
    assert not list(
        alt.variants(
            parse(p.source.replace(".amdhsa_next_free_vgpr 10", "")), loops, **args
        )
    )


def test_pending_rename_and_multi_source():
    p, loops, args = make([READ, DRAIN, VM, WAIT, USE, DRAIN])
    _, seg = g.ranges(p, loops, args["allowed"], args["scopes"], include_fences=True)
    with pytest.raises(ValueError, match="pending transfer return"):
        alt.prove(p, seg, [{"lo": 5, "width": 1, "target": 10, "sites": [3, 5]}])
    p, loops, args = make(
        [
            READ,
            DRAIN,
            "ds_load_b128 v[4:7], v0",
            WAIT,
            "ds_load_b128 v[8:11], v0 offset:16",
            WAIT,
            "v_wmma_f32_16x16x16_f16 v[20:27], v[4:11], v[12:19], v[20:27]",
            DRAIN,
        ],
        count=28,
    )
    _, seg = g.ranges(p, loops, args["allowed"], args["scopes"], include_fences=True)
    assert (4, 8, (3, 5, 7)) in alt.domain(p, seg)[1]
    q, _ = alt.prove(p, seg, [{"lo": 4, "width": 8, "target": 28, "sites": [3, 5, 7]}])
    assert ".vgpr_count: 36" in q.source and "v[28:35]" in q.source


def test_live_intervals_disjoint_and_step_local():
    p, loops, args = make(BODY + BODY)
    args["scopes"] = [list(range(1, 7)), list(range(7, 13))]
    _, q, change = next(alt.variants(p, loops, **args))
    for scope in args["scopes"]:
        assert {change["depctr"]["merged_order"][i] for i in scope} == set(scope)
    assert anchors.replay(p, loops, change, **args).source == q.source
    p, loops, args = make(
        [READ, DRAIN, DS, "ds_load_b32 v6, v0", WAIT, "v_mul_f32 v7, v5, v6", DRAIN]
    )
    _, seg = g.ranges(p, loops, args["allowed"], args["scopes"], include_fences=True)
    with pytest.raises(ValueError, match="lifetime overlap"):
        alt.prove(
            p,
            seg,
            [
                {"lo": j, "width": 1, "target": 10, "sites": [i, 6]}
                for i, j in [(3, 5), (4, 6)]
            ],
        )
