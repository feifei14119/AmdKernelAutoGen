"""The same operations must have the same cost in every GEMM schedule."""

import unittest

from dag_fixture import program
from gemm_model import evaluate_pipeline
from gemm_ops import OperationContext
from gemm_pipeline import analyze_resources, schedule_digest
from gemm_types import Problem, Tile
from hardware import PROFILE_PATH, load_profile


class OperationModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hw = load_profile(PROFILE_PATH)
        cls.p = Problem(384, 512, 640, "fp16", "rcr", (0, 0, 0))

    def setUp(self):
        tile = Tile(2, 2, 2, 2, 32, True, 0, False, 2, 0, 2, 2, 2, "auto")
        self.ir = program(self.p, tile, self.hw)
        self.core = self.ir["phases"]["coreloop"]

    def score(self):
        return evaluate_pipeline(self.ir, self.hw)["coreloop"]

    def test_each_lds_read_uses_its_own_width(self):
        ctx = OperationContext(self.ir, self.p, self.hw)
        step = next(x for x in self.core if x["op"] == "ds_read")
        before = ctx.timing(step)
        step["width_B"] = 4
        analyze_resources(self.ir, self.hw)
        after = ctx.timing(step)
        self.assertEqual(after.count, 4 * before.count)
        self.assertEqual(after.latency, self.hw["lds_completion_cycles"]["read4"])

    def test_bank_factor_changes_service_only(self):
        before = self.score()
        writes = [s for s in self.core if s["op"] == "ds_write"]
        for step in writes:
            step["access"]["bank_factor"] *= 2
        after = self.score()
        self.assertEqual(before["lds_write_tg"]["bytes"], after["lds_write_tg"]["bytes"])
        self.assertAlmostEqual(2 * before["lds_write_tg"]["cycles"], after["lds_write_tg"]["cycles"])
        self.assertEqual(before["lds_wave"], after["lds_wave"])

    def test_per_load_bandwidth_and_prologue_are_independent(self):
        before = evaluate_pipeline(self.ir, self.hw)
        fill = self.ir["phases"]["prologue"]
        first = next(s for s in fill if s["op"] == "global_load")
        first["access"]["width_B"] = 4
        changed = evaluate_pipeline(self.ir, self.hw)
        self.assertEqual(before["coreloop"], changed["coreloop"])
        self.assertGreater(changed["launch"]["services"]["显存读"], before["launch"]["services"]["显存读"])
        load = next(s for s in self.core if s["op"] == "global_load")
        load["access"]["width_B"] = 4
        mixed = self.score()
        base = before["coreloop"]["dram_chip"]
        self.assertEqual(mixed["dram_chip"]["bytes"], base["bytes"])
        self.assertGreater(mixed["dram_chip"]["cycles"], base["cycles"])
        self.assertEqual(mixed["ir_work"]["load_widths"], [4, 16])

    def test_unknown_operation_requires_a_handler(self):
        self.core.append(dict(id=["extra", 0, 0], op="extra", src=[], dst=[], after=[]))
        with self.assertRaisesRegex(ValueError, "未注册.*extra"):
            self.score()

    def test_invalid_access_cannot_silently_use_a_default(self):
        step = next(s for s in self.core if s["op"] == "ds_read")
        digest = schedule_digest(self.ir)
        step["access"]["width_B"] = 6
        self.assertNotEqual(schedule_digest(self.ir), digest)
        with self.assertRaisesRegex(ValueError, "width_B=6"):
            self.score()
        step["access"].update(width_B=16, bank_factor=0)
        with self.assertRaisesRegex(ValueError, "bank_factor=0"):
            self.score()
