"""CPU-only checks for cross-tile comparisons and the hardware control queue."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parents[1]), str(ROOT / "S1_design")]
from workflow import bundle as delivery
from S7_report import offline as renderer


def proposal(folder, symbol, m, cycles, family="group_dag", length=0, control=None):
    problem = dict(m=m, n=32)
    b = SimpleNamespace(cand=dict(symbol=symbol, problem=problem))
    asm = family == "group_dag"
    file = Path("candidates") / symbol / (family + ".s")
    (folder / file.parent).mkdir(exist_ok=True, parents=True)
    (folder / file).write_text(family)
    if asm:
        (folder / file.with_suffix(".flat.s")).write_text("flat " + family)
    proof = dict(control=control, clauses=[dict(start=1, count=length)]) if length else {}
    row = dict(
        id=family,
        stage="asm" if asm else "isa_opt",
        parent=None if asm else "group_dag",
        family=family,
        source=file.name,
        source_sha256=delivery.sha(folder / file),
        interleaving={},
        prediction=dict(sclk_per_k=cycles),
        proof=proof,
    )
    return dict(next(delivery.alternatives(b, [row])), group="single-path")


class DeliveryRank(unittest.TestCase):
    def test_compare_effective_work_and_keep_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            items = [
                proposal(p, "small", 32, 8),
                proposal(p, "large", 128, 16),
                proposal(p, "equal", 64, 8),
                proposal(p, "large", 128, 50, "burst_global_R"),
                proposal(p, "large", 128, 90, "vmem_clause_8", 8, "group_dag"),
                proposal(p, "large", 128, None, "vmem_clause_63", 12, "burst_global_R"),
                proposal(p, "large", 128, None, "vm_drain"),
            ]
            with patch.object(renderer, "write_summary"), patch.object(renderer, "page"):
                delivery.export(p, dict(until="isa_opt"), items)
            summary = delivery.read(p / "summary.json")
            pick = summary["recommendations"][0]
            self.assertEqual(pick["symbol"], "equal")
            self.assertEqual(pick["flop_per_sclk"], 512)
            self.assertEqual(len(pick["ties"]), 2)
            self.assertNotIn("small", " ".join(pick["ties"]))
            queue = delivery.read(p / "handoff.json")["priority"]
            self.assertTrue(set(pick["ties"]) <= set(queue))
            for row in items:
                if row["family"] in ("vmem_clause_63", "burst_global_R", "vm_drain"):
                    self.assertIn(row["source"], queue)
            with self.assertRaisesRegex(ValueError, "control"):
                list(delivery.controls([items[5]]))

    def test_freeze_queued_wave_geometry(self):
        plan = dict(
            candidates=[dict(symbol=str(i), model=dict(threads=32 * i)) for i in range(1, 17)],
            validation_order=["3"],
        )
        self.assertEqual(delivery.wave_contract(plan), 3)
        plan["validation_order"] += ["1", "5", "16"]
        self.assertEqual(delivery.wave_contract(plan), {"1": 1, "3": 3, "5": 5, "16": 16})
        plan["candidates"][4]["model"]["threads"] += 1
        with self.assertRaisesRegex(ValueError, "wave32"):
            delivery.wave_contract(plan)

    def test_bad_timing_is_not_ranked(self):
        for bad in (0, -1, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                delivery.rate(dict(m=1, n=1), bad)
