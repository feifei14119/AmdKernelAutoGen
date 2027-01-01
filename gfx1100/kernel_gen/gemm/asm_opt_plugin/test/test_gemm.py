import unittest
from copy import copy

from asm_opt.analysis import dependencies
from asm_opt.core import digest, read, sha
from asm_opt.frontend import parse
from asm_opt.group.proof import certify
from asm_opt.plugin import contract, load

from asm_opt_plugin.baseline import ROOT, Baseline
from asm_opt_plugin.diagnostics import diagnose, history
from asm_opt_plugin.evaluator import Evaluator
from asm_opt_plugin.mapping import Mapping
from asm_opt_plugin.semantics import check
from asm_opt_plugin.strategies import generate

PLAN = ROOT / "S1_design/plans/run.5FrbLqoA/peak.json"
OLD = ROOT / "S1_design/plans/run.S62N0nRi/peak.json"


@unittest.skipUnless(
    PLAN.exists() and (ROOT / "S3_asm/report" / sha(PLAN)).exists(), "local frozen B fixture absent"
)
class Gemm(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = {}
        for i in read(PLAN)["validation_order"]:
            b = Baseline(PLAN, i)
            p = parse(b.source.read_text())
            plugin, _ = load(ROOT / "asm_opt_plugin")
            plugin.identify(p, dict(plan=PLAN, candidate=i))
            groups, extra = contract(plugin, p)
            graph = dependencies(p, extra)
            cls.items[b.slots] = (plugin.m, graph)

    def test_roundtrip_and_coverage(self):
        for slots, (m, graph) in self.items.items():
            ws, pool, rejected = generate(m, graph, 32)
            self.assertEqual(len(pool), 6 if slots == 1 else 15)
            self.assertEqual(len(set(v["id"] for v in pool)), len(pool))
            self.assertEqual(len(rejected), {1: m.period, 2: 3, 3: 0, 4: 3}[slots])
            if slots in (2, 4):
                self.assertTrue(all("ds_store_b128" in x["reason"] for x in rejected))
            if slots > 1:
                self.assertEqual(
                    {
                        "".join(
                            "C" if x.startswith("acc") else x[5] for x in row["pattern"].split()
                        )
                        for row in pool[:4]
                    },
                    {"ABC", "BAC", "ACB", "BCA"},
                )
            self.assertTrue(
                all("step_L1_" in v["source"] and v["proof"]["completion"] for v in pool)
            )

    def test_reject_group_split_or_barrier_move(self):
        m, graph = self.items[2]
        ids = list(range(len(m.p.code)))
        a = next(g for g in m.groups if m.meta[g.name].get("node") == ("read_A", 1, 0))
        barrier = next(g for g in m.groups if m.meta[g.name].get("node") == ("published", 1, 0))
        for left, right in [(a.ids[0], a.ids[-1]), (barrier.ids[0], a.ids[0])]:
            order = ids.copy()
            order[left], order[right] = order[right], order[left]
            with self.assertRaises(ValueError):
                certify(m.p, graph, m.groups, order)

    def test_shapes_and_identity(self):
        for m, _ in self.items.values():
            b = m.base
            for shape in [(97, 96, b.bk), (96, 96, b.bk, (1, 0, 0)), (960000, 960000, b.bk)]:
                with self.assertRaises(ValueError):
                    b.case(*shape)
            with self.assertRaises(ValueError):
                Baseline(PLAN, b.symbol, ROOT / "S3_asm/report" / sha(PLAN) / "unrelated")
            ev = Evaluator(m, b.source, None)
            ev.verified[sha(b.co)] = {digest(b.cand["problem"])}
            with self.assertRaisesRegex(ValueError, "unverified"):
                ev._call("pairs", b.co, [b.case(96, 96, b.cand["problem"]["k"])])

    def test_bad_operand_and_exit(self):
        m, _ = self.items[2]
        s = m.p.source
        for a, b in [
            ("read_k16 v_frag0, \\slot_next, 0", "read_k16 v_frag1, \\slot_next, 0"),
            ("s_cmp_eq_u32 s[s_left], 1", "s_cmp_eq_u32 s[s_left], 2"),
        ]:
            self.assertIn(a, s)
            with self.assertRaises(ValueError):
                x = Mapping(parse(s.replace(a, b)), m.base)
                check(x, list(range(len(x.p.code))))

    def test_historical(self):
        for k, (m, _) in self.items.items():
            d = history(m)
            self.assertEqual(len(d["samples"]), 66)
            self.assertEqual(
                [
                    d["median"][key]
                    for key in ["interval", "anchor_lgkm", "anchor_vm", "next_read_minus_last_wmma"]
                ],
                {
                    1: [844, 348, 9, 358],
                    2: [886, 165, 2, 265],
                    3: [657, 184, 4, 265],
                    4: [840, 127.5, 4, 265],
                }[k],
            )
            with self.assertRaises(ValueError):
                diagnose(m, dict(unit="ATT ticks", waves=[dict(events=[])]))

    @unittest.skipUnless(
        OLD.exists() and (ROOT / "S3_asm/report" / sha(OLD)).exists(), "local A ATT absent"
    )
    def test_legacy_trace_only(self):
        # A predates model_timing. Only replay its ATT with a byte-identical CO.
        for k, (m, _) in self.items.items():
            b = m.base
            prior = ROOT / "S3_asm/report" / sha(OLD) / b.symbol
            self.assertEqual(sha(prior / "verified.co"), sha(b.co))
            old = copy(b)
            old.report = prior
            old.co = prior / "verified.co"
            d = history(Mapping(m.p, old))
            self.assertEqual(d["median"]["interval"], {1: 844, 2: 872, 3: 657, 4: 836.5}[k])
            with self.assertRaises(ValueError):
                Baseline(OLD, b.symbol)
