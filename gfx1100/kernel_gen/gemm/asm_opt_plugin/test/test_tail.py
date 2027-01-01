"""CPU path checks of the generated full-tile loops without saved plans or GPU artifacts."""

import sys
import unittest
from pathlib import Path

from asm_opt.frontend import parse

from asm_opt_plugin.mapping import Mapping
from asm_opt_plugin.semantics import check, path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "S1_design"))
from gemm_pipeline import lower_pipeline
from gemm_types import Problem, Tile
from scheduler.graph import Graph, Structure

from S3_asm.generate import FAMILIES, StaticInput, render


def fixture(slots):
    bk, copies, depth, stagger = FAMILIES[slots]
    problem = Problem(192, 288, 20 * bk, "fp16", "rcr", (8, 16, 7))
    tile = Tile(2, 2, 3, 3, bk, True, 0, False, depth, stagger, slots, vgpr_buffers=2)
    graph = Graph(problem, tile, Structure("AB", copies, 1 if slots <= 2 else 2))
    pipe = lower_pipeline(problem, tile, 2, graph=graph, order=graph.reference())
    pipe["macro_bound"] = {"windows": []}
    c = {"kernel_symbol": "gemm_tail", "symbol": "tail", "lds": 2 * 96 * bk * 2 * slots}
    return StaticInput(c, pipe, bk, slots)


class Tail(unittest.TestCase):
    def test_rotations_and_stagger(self):
        for slots, period in enumerate((2, 2, 6, 4), 1):
            base = fixture(slots)
            m = Mapping(parse(render(base, "s")), base)
            self.assertEqual(m.period, period)
            self.assertTrue(m.clamped)
            self.assertFalse(m.by_remainder)
            self.assertNotIn("remainder", m.p.source)
            entries = {groups[0].ids[0] for groups in m.by_step.values()}
            order = range(len(m.p.code))
            for case in check(m, order):
                t = case["tiles"]
                high = case["high_wave"]
                packs = 2 - high if slots == 3 else 3
                depth = base.pipe["prefetch_tiles"]
                self.assertEqual(case["counts"]["acc"], t * 9 * m.slices)
                self.assertEqual(case["counts"]["write_A"], (t + (slots > 2)) * packs)
                issued = [x for x, _ in path(m, t, high, order)]
                self.assertEqual(sum(x.id in entries for x in issued), t - 1)
                self.assertEqual(
                    sum(
                        x.kind == "wmma"
                        and m.meta[m.roles[x.id]]["phase"] == "epilogue"
                        for x in issued
                    ),
                    9 * m.slices,
                )
                addresses = [
                    pos
                    for x, pos in path(m, t, high, order)
                    if m.meta[m.roles[x.id]]["tag"] == "load_A"
                ]
                self.assertEqual(
                    addresses,
                    [
                        (base.pipe["stagger"] + min(i, t - 1)) % t
                        for i in range(t + depth - 1)
                        for _ in range(packs)
                    ],
                )

    def test_unsafe_paths(self):
        for slots, before, after in [
            (1, "s_barrier\n    read_k16 v_frag0, 0", "read_k16 v_frag0, 0"),
            (1, "s[s_a+1], 0", "s[s_b+1], 0"),
            (1, "s[s_byte_k], 1, 0", "s[s_byte_k], 1, 1"),
            (1, "s[s_left], s[s_tiles]", "s[s_left], 20"),
            (2, "s[s_pos], 6", "s[s_pos], 5"),
            (2, "s_cbranch_scc1 .Ltail0", "s_cbranch_scc1 .Ltail1"),
            (2, "read_k16 v_frag1, 1, 2", "read_k16 v_frag1, 0, 2"),
            (3, "wait_vmem_wave 8, 4", "wait_vmem_wave 8, 5"),
            (3, "s_cbranch_scc1 .Lpa_done", "s_cbranch_scc0 .Lpa_done"),
            (3, "compute_k16 v_frag1", "compute_k16 v_frag0"),
            (4, "s_cbranch_scc1 .Lperiod", "s_cbranch_scc0 .Lperiod"),
            (4, "s_cbranch_scc1 .Ltail2", "s_cbranch_scc1 .Ltail3"),
            (4, "advance_pos 2", "advance_pos 3"),
            (4, "s_waitcnt vmcnt(0)", "s_waitcnt vmcnt(1)"),
            (
                4,
                ".Lconsume:\n    s_waitcnt lgkmcnt(0)",
                ".Lconsume:\n    s_waitcnt lgkmcnt(1)",
            ),
            (4, "s_waitcnt_vscnt null, 0", "s_waitcnt_vscnt null, 1"),
            (4, "compute_k16 v_frag1", "compute_k16 v_frag1\n    compute_k16 v_frag1"),
        ]:
            with self.subTest(slots=slots, change=after):
                base = fixture(slots)
                source = render(base, "s")
                self.assertIn(before, source)
                with self.assertRaises(ValueError):
                    m = Mapping(parse(source.replace(before, after)), base)
                    check(m, range(len(m.p.code)))

    def test_trace_includes_direct_exit_and_peeled_tile(self):
        from asm_opt_plugin.diagnostics import diagnose
        from asm_opt_plugin.l2.plugin import diagnose as diagnose_l2

        for slots in range(1, 5):
            base = fixture(slots)
            m = Mapping(parse(render(base, "s")), base)
            order = list(range(len(m.p.code)))
            for high in range(2 if slots == 3 else 1):
                events = [
                    {"id": x.id, "text": x.text, "issue": t, "duration": 1, "stall": 0}
                    for t, (x, _) in enumerate(path(m, 20, high, order))
                ]
                trace = {
                    "unit": "ATT ticks",
                    "waves": [{"wave": "fixture", "events": events}],
                }
                for fn, args in [(diagnose, ()), (diagnose_l2, (order,))]:
                    rows = fn(m, trace, *args)["waves"][0]["tiles"]
                    self.assertEqual(len(rows), 20)
                    self.assertEqual(
                        sum(len(g["ids"]) for g in rows[-1] if g["tag"] == "acc"),
                        9 * m.slices,
                    )
                # Removing a single WMMA from the peeled block invalidates both traces.
                events.pop(
                    max(
                        i
                        for i, e in enumerate(events)
                        if m.p.code[e["id"]].kind == "wmma"
                    )
                )
                for fn, args in [(diagnose, ()), (diagnose_l2, (order,))]:
                    with self.assertRaises(ValueError):
                        fn(m, trace, *args)
