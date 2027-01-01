"""Offline regression using the checked-in hardware trace and production issue logic."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dag_fixture import program
from gemm_ops import OperationContext
from gemm_types import OP, Problem, Tile
from hardware import PROFILE_PATH, ensure_capture, load_profile, resolve_profile


class IssueTraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(PROFILE_PATH.read_text())
        cls.hw = resolve_profile(cls.record)
        cls.samples = cls.record["captures"]["issue_trace"]["samples"]["rows"]
        p = Problem(384, 768, 1280, "fp16", "rcr", (0, 0, 0))
        ir = program(p, Tile(2, 2, 2, 3, 32, True, 0, False, 2, 2, 2, 2, 2, "auto"), cls.hw)
        cls.ctx = OperationContext(ir, p, cls.hw)

    def test_wmma_clock_slope_and_legacy_replay(self):
        captures = dict(self.record["captures"])
        captures.pop("issue_trace")
        old = resolve_profile(dict(self.record, captures=captures))
        self.assertNotIn("lds_issue", old)
        for dtype in ("fp16", "bf16", "int8"):
            isa = OP[dtype].split()[0]
            rows = self.samples[isa]
            period = (rows["64"]["shader_ticks"] - rows["16"]["shader_ticks"]) / 48
            self.assertEqual(self.hw["math_wave_cycles"][isa], period)
            self.assertAlmostEqual(rows["3"]["shader_ticks"] - rows["1"]["shader_ticks"], 2 * period, delta=4)
            self.assertNotEqual(old["math_wave_cycles"][isa], period)
        self.assertEqual(old["math_wave_cycles"]["v_fma_f32"], self.hw["math_wave_cycles"]["v_fma_f32"])

    def test_geometries_and_widths_use_one_tg_slope(self):
        sample = self.record["captures"]["issue_trace"]["samples"]
        for w in (1, 2, 4, 6, 8, 12, 16):
            group = sample if w == 4 else sample["other_waves"][str(w)]
            ctx = OperationContext(dict(self.ctx.ir, waves_per_tg=w), self.ctx.problem, self.hw)
            slots = (w + 3) // 4
            self.assertEqual(group["traces_per_case"], 24 * slots)
            self.assertEqual(group["shader_samples_per_case"], 48 * w)
            field = "tg_max_ticks" if slots > 1 else "shader_ticks"
            for op in ("read", "write"):
                for width in (4, 8, 12, 16):
                    key = op + str(width)
                    rows = group["rows"][key]
                    n = 64 if width == 4 else 32
                    period = (rows[str(n)][field] - rows["16"][field]) / (n - 16)
                    curve = ctx.lds_issue[key]
                    self.assertEqual(curve["period"], period)
                    self.assertEqual(len(curve["lead_cycles"]), n * slots)
                    self.assertEqual(set(group["conflict_ratios"][key]), {"bank", "segment", "vgpr"})
                    step = dict(
                        op="ds_" + op,
                        access=dict(scope="wave", width_B=width, bank_factor=1, payload_B=width * 32 * n),
                        usage={"vgpr_write_max" if op == "read" else "vgpr_read_max": n * width // 4},
                    )
                    t = ctx.timing(step)
                    self.assertEqual(t.count, n * slots)
                    self.assertAlmostEqual(t.latency, self.hw["lds_completion_cycles"][key])
                    if width in (8, 12):
                        self.assertAlmostEqual(t.services[0][1] * slots, period)
            isa = ctx.ir["instruction"].split()[0]
            rows = group["rows"][isa]
            expected = (rows["64"][field] - rows["16"][field]) / 48
            self.assertEqual(ctx.timing(dict(op="wmma", count=1)).issue_gap, expected)

    def test_partial_calibration_is_rejected(self):
        for field in ("quality", "offsets", "waves"):
            record = json.loads(PROFILE_PATH.read_text())
            other = record["captures"]["issue_trace"]["samples"]["other_waves"]
            if field == "quality":
                other["2"]["quality"]["series"]["write12"]["accepted"] = 2
            elif field == "offsets":
                other["8"]["rows"]["read8"]["32"]["simd_offsets"].pop()
            else:
                other.pop("6")
            with self.assertRaisesRegex(ValueError, "issue_trace"):
                resolve_profile(record)

    def test_old_four_wave_profile_replays_and_ensure_upgrades_atomically(self):
        record = json.loads(PROFILE_PATH.read_text())
        samples = record["captures"]["issue_trace"]["samples"]
        for key in ("quality", "other_waves", "conflict_ratios"):
            samples.pop(key)
        with TemporaryDirectory() as directory:
            path = Path(directory) / PROFILE_PATH.name
            path.write_text(json.dumps(record))
            before = path.read_bytes()
            self.assertNotIn("other_waves", load_profile(path)["lds_issue"])
            trace = self.record["captures"]["issue_trace"]
            invalid = json.loads(json.dumps(trace))
            invalid["samples"]["quality"]["series"]["read4"]["accepted"] = 1
            with patch("hardware.collect_probe", return_value=invalid):
                with self.assertRaisesRegex(ValueError, "issue_trace"):
                    ensure_capture(path.parent)
            self.assertEqual(path.read_bytes(), before)
            with patch("hardware.collect_probe", return_value=trace) as collect:
                ensure_capture(path.parent)
                collect.assert_called_once_with("issue_trace")
            self.assertIn("other_waves", load_profile(path)["lds_issue"])

    def test_invalid_trace_is_not_a_calibration(self):
        record = json.loads(PROFILE_PATH.read_text())
        rows = record["captures"]["issue_trace"]["samples"]["rows"]
        rows["read16"]["32"]["issue_offsets"][2] = 0
        with self.assertRaisesRegex(ValueError, "issue_trace"):
            resolve_profile(record)
