"""Final-use lookahead may change with grid, orientation and phase."""

from dataclasses import replace

import pytest
from scheduler.synthesis import final_use, Product, grouping, load_space, proposals
from scheduler.graph import Structure
from gemm_types import Problem, Tile


@pytest.mark.parametrize(
    "axis,staged", [(0, "A"), (0, "B"), (1, "A"), (1, "B"), (0, ""), (1, "AB")]
)
def test_skip_final_operands_in_every_phase(axis, staged):
    cells = grouping(3, 5, 1, axis, "stripe")
    spec = Product(staged, 1, 1, 1, ((2,) * 3, (2,) * 5), cells, ((1,) * 3, (1,) * 5))
    out = final_use(spec, 5)
    assert out.leads == tuple(
        (1,) * n if x in staged else (2,) * (n - 1) + (1,) for x, n in zip("AB", (3, 5))
    )
    both = replace(spec, phases=(cells[::-1],))
    out = final_use(both, 5)
    assert out.leads == tuple(
        (1,) * n if x in staged else (1,) + (2,) * (n - 2) + (1,)
        for x, n in zip("AB", (3, 5))
    )
    assert final_use(out, 5) == out


@pytest.mark.parametrize("bk", [16, 32, 48])
def test_parent_read_lead_and_original_variants_are_preserved(bk):
    p = Problem(768, 768, bk * 20, "fp16", "rcr", (0, 0, 0))
    t = Tile(2, 2, 3, 3, bk, True, 0, False, 2, 0, 2, 1, 2)
    item = ("test", p, t, Structure("A", 2, 1, 1), False)
    options = load_space()
    base = dict(options, leads=[v for v in options["leads"] if v != "last_use"])
    original = {r[3] for r in proposals(item, base)}
    enriched = {r[3] for r in proposals(item, options)}
    assert original <= enriched
    assert all(s.read_lead == min(bk // 16, max(map(max, s.leads))) for s in enriched)
    if bk == 16:
        assert enriched - original
