import unittest

from peekperf_regression import deliver
from peekperf_regression.cost_gap import decompose


class Gap(unittest.TestCase):
    def test_additive_but_independent_batches(self):
        fit = dict(intercept=4.0, slope_per_tile=0.29, residuals=[-0.2, 0.1])
        x = decompose(7.3, 10.3, 0.25, 20, fit)
        self.assertAlmostEqual(x["model_remainder"], 2.3)
        self.assertAlmostEqual(x["fixed_delta"], 1.7)
        self.assertAlmostEqual(x["steady_delta"], 0.8)
        self.assertAlmostEqual(x["residual"], 0.5)
        self.assertAlmostEqual(x["total"], 3.0)
        self.assertAlmostEqual(x["max_fit_residual"], 0.2)

    @unittest.skipUnless((deliver.ROOT / "S5_isaOpt/out/hardware/summary.json").is_file(), "no delivery")
    def test_adopted_side_and_finite_bounds(self):
        data = deliver.read(deliver.ROOT / "S5_isaOpt/out/hardware/summary.json")
        if data.get("schema") == "core-winner/1":
            self.assertAlmostEqual(data["design_percent"], 100 * data["rate"] / data["design"])
            self.assertGreater(data["cycles"], 0)
            return
        if data.get("schema") == "core-online/1":
            self.assertEqual(data["objective"], "core_sclk")
            self.assertEqual(max(data["kernels"], key=lambda r: r["rate"])["winner"], data["winner"])
            for r in data["kernels"]:
                self.assertAlmostEqual(r["design_percent"], 100 * r["rate"] / r["design"])
                self.assertGreater(r["cycles"], 0)
                if r["stage"] == "asm":
                    self.assertEqual(r["winner"], r["ids"][0])
            return
        for r in data["rows"]:
            gap = r["gap"]
            column = "candidate_us" if r["level"] == "L2" else "baseline_us"
            self.assertEqual(gap["side"], column)
            self.assertAlmostEqual(
                gap["total"], gap["fixed_delta"] + gap["steady_delta"] + gap["residual"]
            )
            for point, rec in zip(gap["points"], r["series"], strict=True):
                self.assertEqual(point["measured_us"], rec[column])
                self.assertEqual(point["model_us"], max(point["device_us"], gap["dispatch_us"]))
                if point["k"] == r["problem"]["k"]:
                    self.assertAlmostEqual(point["model_us"], r["model_us"])


@unittest.skipUnless((deliver.ROOT / ".workflow/active.json").exists(), "no local workflow")
class Review(unittest.TestCase):
    def test_recompute_same_plan(self):
        from pathlib import Path
        from peekperf_regression import review_design

        state = deliver.read(deliver.ROOT / ".workflow/active.json")
        if "result" not in state["done"]:
            self.skipTest("no final result")
        src = Path(state["plan"])
        report = review_design.compare(src, src, deliver.ROOT / "S5_isaOpt/out/hardware")
        self.assertEqual(report["new_unmeasured"], [])
        for row in report["rows"]:
            self.assertEqual(row["status"], "recomputed")
            self.assertEqual(row["before"], row["after"])
