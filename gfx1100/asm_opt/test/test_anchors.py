"""DAG and synchronization counterexamples without matrix instructions."""

from copy import deepcopy

import pytest

from asm_opt.analysis import cfg
from asm_opt.bursts import remap_loops
from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2, validate
from asm_opt.frontend import parse
from asm_opt.micro import anchors, bridge, frontier

A = "v_mov_b32 v20, v3"
B = "v_add_f32 v21, v4, v5"
RA = "ds_load_b32 v3, v0"
RB = "ds_load_b32 v4, v1"
WAIT = "s_waitcnt lgkmcnt(0)"


def core(*ops):
    p = parse("\n".join([MODE2, *ops, "s_endpgm"]))
    validate(p, mandatory=True)
    return p, [{"positions": list(range(1, len(p.code) - 1))}]


def edits(order, guards=()):
    return {
        "depctr": {
            "merged_order": order,
            "moves": {},
            "limits": {},
            "anchors": True,
            "fifo": True,
            "arithmetic": True,
        },
        "guards": list(guards),
    }


def test_split_between_two_distinct_overwrites():
    p, loops = core(A, B, DRAIN, RA, RB, WAIT)
    loop = loops[0]["positions"]
    desired = [MODE2, A, DRAIN, RA, B, DRAIN, RB, WAIT, "s_endpgm"]
    options = list(anchors.variants(p, loops, fifo=True))
    _, q, proof = next(
        row for row in options if [x.text for x in row[1].code] == desired
    )
    assert proof["guards"] == [5]
    assert not any(
        len(q.code) > len(p.code)
        for _, q, _ in bridge.variants(p, loops, fixed_only=True)
    )
    assert remap_loops(loops, proof)[0]["positions"] == loop + [7]
    assert anchors.replay(p, loops, proof).source == q.source
    assert not list(anchors.variants(p, loops, limit=0))
    with pytest.raises(ValueError):
        anchors.replay(p, loops, proof, allowed={1, 2, 3, 4})
    for guard in ([], [0], [5, 5], [6], [3]):
        bad = deepcopy(proof)
        bad["guards"] = guard
        with pytest.raises(ValueError):
            anchors.replay(p, loops, bad)
    with pytest.raises(ValueError):
        anchors.replay(p, loops, proof, scopes=[[1, 2, 3], [4, 5, 6]])
    with pytest.raises(ValueError):
        anchors.replay(p, [{"positions": [1, 2]}, {"positions": [3, 4, 5, 6]}], proof)
    with pytest.raises(ValueError, match="operator edge"):
        anchors.replay(
            p, loops, proof, extra=[Edge(2, 3, "Semantic", "genuine release")]
        )


def test_move_a_spare_instead_of_adding_an_instruction():
    p, loops = core(A, B, DRAIN, DRAIN, RA, RB, WAIT)
    expected = [MODE2, A, DRAIN, RA, B, DRAIN, RB, WAIT, "s_endpgm"]
    variants = list(anchors.variants(p, loops))
    _, q, proof = next(
        row for row in variants if [x.text for x in row[1].code] == expected
    )
    assert not proof.get("guards") and len(p.code) == len(q.code)
    with pytest.raises(ValueError, match="operator edge"):
        anchors.replay(
            p, loops, proof, extra=[Edge(4, 5, "Semantic", "guard before load")]
        )


def test_only_safe_fence_inversions_and_no_false_drain():
    p, loops = core(RA, WAIT, A, DRAIN, RB, WAIT)
    with pytest.raises(ValueError, match="asynchronous crossing"):
        anchors.replay(p, loops, edits([0, 1, 3, 2, 4, 5, 6, 7]))
    with pytest.raises(ValueError, match="fixed stream"):
        anchors.replay(p, loops, edits([0, 1, 5, 2, 3, 4, 6, 7]))
    with pytest.raises(ValueError, match="unnecessary VA guard"):
        anchors.replay(p, loops, edits([0, 1, 2, 4, 3, 5, 6, 7], [5]))
    # Do not treat any unrelated partial threshold as a movable release.
    p, loops = core(A, "s_waitcnt_depctr depctr_va_vdst(1)", B, DRAIN, RA, RB, WAIT)
    with pytest.raises(ValueError):
        anchors.replay(p, loops, edits([0, 3, 2, 1, 4, 5, 6, 7, 8]))


def test_backedge_and_alternate_exit_preserve_real_debt():
    p, loops = core(".loop:", RB, WAIT, B, A, DRAIN, RA, WAIT, "s_cbranch_scc1 .loop")
    bad = edits([0, 1, 2, 4, 5, 6, 7, 3, 8, 9])
    with pytest.raises(ValueError, match="Mode 2 needs"):
        anchors.replay(p, loops, bad)
    assert frontier.future_accesses(p)[7]
    assert not frontier.future_accesses(p, protected={1})[7]
    # Same displacement, with a completely legal local protection at reentry.
    good = edits([0, 5, 1, 2, 4, 6, 7, 3, 8, 9], [5])
    child = anchors.replay(p, loops, good)
    assert cfg(child)[0][9] == [1, 10] and child.code[1].text == DRAIN
    p, l = core(
        B,
        A,
        DRAIN,
        RA,
        WAIT,
        "s_cbranch_scc0 .exit",
        "s_branch .done",
        ".exit:",
        RB,
        WAIT,
        ".done:",
    )
    with pytest.raises(ValueError, match="Mode 2 needs"):
        anchors.replay(p, l, edits([0, 2, 3, 4, 5, 1, 6, 7, 8, 9, 10]))


@pytest.mark.parametrize(
    "unsupported",
    ["s_delay_alu 0", "s_mov_b32 exec_lo, 0", "v_readlane_b32 s7, v11, 0"],
)
def test_no_opaque_approval(unsupported):
    p, loops = core(unsupported, A, B, DRAIN, RA, RB, WAIT)
    assert not list(anchors.variants(p, loops))


def test_no_due_in_last_slot():
    p, loops = core("v_mov_b32 v9, v11", RA, DRAIN, WAIT)
    assert list(anchors.variants(p, loops))


def test_joint_rotation():
    from asm_opt.test.test_rotation import make, setup

    p, loops = make(setup())
    rows = list(anchors.rotated(p, loops, fifo=True))
    assert rows
    for _, q, proof in rows:
        assert anchors.replay(p, loops, proof).source == q.source
        with pytest.raises(ValueError):
            anchors.replay(p, loops, dict(proof, guards=[5]))
        bad = deepcopy(proof)
        bad["allocation"]["batch"][0]["target"] = 1
        with pytest.raises(ValueError):
            anchors.replay(p, loops, bad)
