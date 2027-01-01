"""Joint dispatch is independent of operator type and matrix usage."""

import pytest

from asm_opt.core import Edge
from asm_opt.depctr import DRAIN, MODE2
from asm_opt.frontend import parse
from asm_opt.micro import continuation, depctr, frontier


def make(body):
    p = parse("\n".join([MODE2, ".L:", *body, "s_endpgm"]))
    return p, [{"positions": list(range(1, len(p.code) - 1))}]


V = "v_mov_b32 v9, v8"
A = "v_add_f32 v6, v7, v3"
B = "v_mul_f32 v10, v6, v4"
READ = "ds_load_b32 v4, v0"
WAIT = "s_waitcnt lgkmcnt(0)"


def test_transitive_users_first():
    p, loops = make([V, A, B, DRAIN, READ, WAIT])
    rows = list(frontier.variants(p, loops))
    assert rows
    for tag, child, proof in rows:
        assert tag.startswith("frontier_")
        assert proof["depctr"]["arithmetic"]
        order, edits = depctr.binary_order(list(range(len(p.code))), proof)
        assert not edits and order[1:6] == [2, 3, 4, 5, 1]
        assert [x.text for x in child.code] == [p.code[i].text for i in order]
        assert continuation.identity(list(range(len(order))), proof)[2] == tag
    assert not list(
        frontier.variants(p, loops, extra=[Edge(1, 2, "Semantic", "keep first")])
    )
    assert not list(frontier.variants(p, loops, allowed=set(range(2, 7))))
    assert not list(frontier.variants(p, loops, scopes=[[1], [2, 3, 4, 5, 6]]))
    assert not list(
        frontier.variants(p, [{"positions": [1]}, {"positions": [2, 3, 4, 5, 6]}])
    )


def test_ungated_prefetch():
    p, loops = make([V, A, READ, WAIT])
    rows = list(frontier.variants(p, loops))
    assert rows and rows[0][1].code[1].text == READ


@pytest.mark.parametrize(
    "fence",
    [
        WAIT,
        "s_barrier",
        "s_waitcnt vmcnt(3)",
        "s_nop 0",
        "s_waitcnt_depctr depctr_va_vdst(2)",
    ],
)
def test_anchor(fence):
    p, loops = make([V, fence, A, B, DRAIN, READ, WAIT])
    assert not list(frontier.variants(p, loops))


def test_deadline_includes_branch():
    p, loops = make(
        [
            A,
            B,
            DRAIN,
            "ds_load_b32 v7, v0",
            WAIT,
            "s_cbranch_scc0 .exit",
            DRAIN,
            ".exit:",
            READ,
            WAIT,
        ]
    )
    expected = frontier.future_accesses(p)
    assert expected[4] & (1 << (4 + 256))
    for _, _, proof in frontier.variants(p, loops):
        order = proof["depctr"]["merged_order"]
        assert order.index(2) < order.index(3)


def test_raw_war_waw():
    for first, second in ((A, B), (B, A), (A, "v_mov_b32 v6, v7")):
        p, _ = make([first, second])
        with pytest.raises(ValueError, match="arithmetic dependence"):
            frontier.verify_arithmetic(p.code, [0, 2, 1, 3])


def test_first_use_and_cuts():
    p, loops = make([READ, WAIT, A, B])
    assert frontier.first_use(p.code, loops)[1] == 1
    alu = [0, 1, 2, 3]
    cuts = [[1, 4, [5]], [2, 4, [6]], [3, 4, [7]]]
    # Urgent first packet should launch alone. If second is urgent, wait one
    # more arithmetic position for it and share the first two.
    assert frontier.batches(alu, cuts, [1, 20, 20], 2) == [0, 5, 1, 2, 6, 7, 3]
    assert frontier.batches(alu, cuts, [20, 2, 20], 2) == [0, 1, 5, 6, 2, 7, 3]
    assert frontier.batches(alu, [[2, 4, [5]], [1, 1, [6]]], [3, 4], 2) is None


def test_positional_and_matrix_hazards():
    p, _ = make([V, "s_delay_alu instid0(VALU_DEP_1)", A])
    assert not frontier.sortable(p.code)
    p, _ = make(
        [
            "v_wmma_f32_16x16x16_f16 v[8:15], v[16:23], v[24:31], v[8:15]",
            V,
            "v_wmma_f32_16x16x16_f16 v[32:39], v[8:15], v[24:31], v[32:39]",
        ]
    )
    assert not frontier.sortable(p.code)
