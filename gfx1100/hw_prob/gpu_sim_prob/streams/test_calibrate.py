"""Offline tests for the generator and independent-run filter."""
from copy import deepcopy
import unittest

from .calibrate import aggregate, select
from .probe import CASES, DS, PATTERNS, WAVES, WIDTHS, address, burst


def series(ticks=160):
    return {"16": {"shader_ticks": ticks, "tg_max_ticks": ticks},
            "32": {"shader_ticks": 288, "tg_max_ticks": 288,
                   "issue_offsets": [0, 1, 32, 33, 64, 65], "tail_gap": 16}}


class CalibrationTests(unittest.TestCase):
    def test_same_position_outlier_and_alternating_gaps(self):
        runs = {i: series() for i in range(1, 5)}
        runs[1]["32"]["issue_offsets"][-1] = 300
        self.assertIsNone(select(dict(list(runs.items())[:3]), 3))
        chosen, audit = select(runs, 3)
        self.assertEqual(chosen, series())
        self.assertEqual(audit["accepted"], 3)
        self.assertIn("issue_offsets[5]", audit["rejected"][1])

    def test_corrupt_clock_and_slope_require_replacement(self):
        def sample(i):
            mov = {"16": dict(shader_ticks=32, tg_max_ticks=32),
                   "64": dict(shader_ticks=80, tg_max_ticks=80, tail_gap=2 if i == 1 else 1)}
            from .probe import WMMA
            wmma = {"1": dict(shader_ticks=54), "3": dict(shader_ticks=122),
                    "16": dict(shader_ticks=564, tg_max_ticks=564),
                    "64": dict(shader_ticks=2196, tg_max_ticks=2196, tail_gap=17)}
            rows = {key: deepcopy(wmma) for key in WMMA}
            rows.update(v_mov_b32_e32=mov, test=series(20 if i == 2 else 160))
            return dict(waves_per_tg=4, rows=rows)

        with self.assertRaisesRegex(ValueError, "no reproducible calibration"):
            aggregate(sample, attempts=4)
        result = aggregate(sample, attempts=5)
        self.assertEqual(result["rows"]["test"], series())
        self.assertIn(1, result["quality"]["failed"])
        self.assertIn(2, result["quality"]["series"]["test"]["rejected"])

    def test_native_isa_and_lds_bounds(self):
        for waves in WAVES:
            for width in WIDTHS:
                stride = 16 if width == 12 else width
                for pattern in ("", *PATTERNS):
                    # Evaluate only the generated integer address expression.
                    expr = address(width, pattern).replace("threadIdx.x", "tid").replace(" / ", " // ")
                    code = compile(expr, "<address>", "eval")
                    addrs = [eval(code, {"__builtins__": {}, "tid": i}) for i in range(32 * waves)]
                    self.assertEqual(len(set(addrs)), len(addrs))
                    self.assertTrue(all(a % stride == 0 for a in addrs))
                    if pattern == "segment":
                        self.assertTrue(all(a % 128 == i * stride % 128 for i, a in enumerate(addrs)))
                    if pattern == "bank":
                        self.assertTrue(all(a % 128 == 0 for a in addrs))
                    for op in ("read", "write"):
                        key = f"{op}{width}"
                        case = key + ("_" + pattern if pattern else "")
                        n = max(count for name, count in CASES if name == case)
                        _, lines = burst(case, n, waves)
                        instructions = [s for s in lines if s.startswith("ds_")]
                        self.assertEqual(len(instructions), n)
                        for line in instructions:
                            self.assertEqual(line.split()[0], DS[key])
                            self.assertLessEqual(max(addrs) + width + int(line.split(":")[-1]), 65536)


if __name__ == "__main__":
    unittest.main()
