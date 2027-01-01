"""Move only register work through fixed synchronization, including backedges."""

import pytest
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import bridge


def program(*body):
    p = parse("\n".join([MODE2, *body, "s_endpgm"]))
    return p, [{"positions": list(range(1, len(p.code) - 1))}]


ADD = "v_add_f32 v9, v8, v6"
READ = "ds_load_b32 v3, v0"
WAIT = "s_waitcnt lgkmcnt(0)"
USE = "v_mul_f32 v4, v3, v5"


@pytest.mark.parametrize("fence", [WAIT, "s_barrier", "s_waitcnt vmcnt(0)"])
def test_cross_stable_order(fence):
    p, loops = program(READ, fence, ADD, DRAIN)
    found = list(bridge.variants(p, loops))
    assert any(x.code[1].text == ADD for tag, x, proof in found)
    for _, _, proof in bridge.variants(
        p, loops, extra=[Edge(2, 3, "Semantic", "strict")]
    ):
        ids = proof["depctr"]["merged_order"]
        assert ids.index(2) < ids.index(3)
    assert not list(bridge.variants(p, loops, scopes=[[1, 2], [3, 4]]))
    assert not list(bridge.variants(p, loops, allowed={1, 2, 4}))


def test_inherited_and_conditional_request():
    p, loops = program("s_cbranch_scc0 .skip", READ, ".skip:", WAIT, USE, DRAIN)
    with pytest.raises(ValueError, match="asynchronous crossing"):
        bridge.check(p, [0, 1, 2, 4, 3, 5, 6])
    for _, _, proof in bridge.variants(p, loops):
        ids = proof["depctr"]["merged_order"]
        assert ids.index(3) < ids.index(4)
    p, _ = program(".again:", WAIT, USE, DRAIN, READ, "s_cbranch_scc0 .again")
    with pytest.raises(ValueError, match="asynchronous crossing"):
        bridge.check(p, [0, 2, 1, 3, 4, 5, 6])


def test_source_and_destination():
    p, _ = program(READ, WAIT, "v_mov_b32 v0, v1", DRAIN)
    with pytest.raises(ValueError, match="asynchronous crossing"):
        bridge.check(p, [0, 1, 3, 2, 4, 5])
    with pytest.raises(ValueError, match="fixed stream"):
        bridge.check(p, [0, 2, 1, 3, 4, 5])
    p, _ = program(READ, WAIT, USE, ADD, DRAIN)
    # USE stays at index 3 while the fence moves to 4.
    with pytest.raises(ValueError, match="asynchronous crossing"):
        bridge.check(p, [0, 1, 4, 3, 2, 5, 6])


def test_unknown_and_combined():
    p, loops = program(READ, "s_waitcnt vmcnt(0) lgkmcnt(0)", ADD, DRAIN)
    for _, _, proof in bridge.variants(p, loops):
        ids = proof["depctr"]["merged_order"]
        assert ids.index(2) < ids.index(3)
    p, loops = program(READ, WAIT, ADD, "s_mov_b32 exec_lo, 1", DRAIN)
    assert not list(bridge.variants(p, loops))


def test_versioned_bridge_and_bank_fallback():
    from asm_opt.micro import generations as g

    # Fill all but one contiguous two-register hole. The original v[4:5]
    # starts even, while the only available v[253:254] starts odd.
    seq = [
        MODE2,
        "v_mov_b32 v255, v0",
        *[f"v_mov_b32 v{k}, v0" for k in range(3, 253) if k not in (4, 5)],
        DRAIN,
        ".body:",
        "v_mov_b32 v10, v4",
        DRAIN,
        "ds_load_b64 v[4:5], v0",
        WAIT,
        "v_add_f32 v6, v4, v5",
        "s_endpgm",
        ".amdhsa_next_free_vgpr 256",
        ".amdgpu_metadata",
        "  .vgpr_count: 256",
        ".end_amdgpu_metadata",
    ]
    p = parse("\n".join(seq))
    start = p.labels[".body"]
    loops = [{"positions": list(range(start, start + 5))}]
    active, segs = g.ranges(p, loops, None, [], include_fences=True)
    assert not g.split(p, loops, active, segs, [])
    new = g.split(p, loops, active, segs, [], prefer_bank=True)
    assert len(new) == 1 and new[0]["target"] == 253
    selected = [
        (tag, q, r) for tag, q, r in bridge.variants(p, loops) if "allocation" in r
    ]
    assert selected
    for tag, q, r in selected:
        assert tag.endswith("_flex")
        assert r["allocation"]["batch"] == new
        assert "ds_load_b64 v[253:254], v0" in q.source
        assert "v_add_f32 v6, v253, v254" in q.source
        assert "v_mov_b32 v10, v4" in q.source
