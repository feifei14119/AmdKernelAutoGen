"""Timing display must be reproducible from the frozen model without changing its score."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from gemm_model import evaluate_pipeline
from gemm_pipeline import (
    analyze_resources,
    lower_pipeline,
    render_web,
    schedule_digest,
    serialize,
    timing_templates,
)
from gemm_types import Problem, Tile
from hardware import PROFILE_PATH, load_profile
from scheduler.graph import Graph, Structure

HERE = Path(__file__).resolve().parents[1]


class PipelineTimingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hw = load_profile(PROFILE_PATH)

    def pipeline(self, staged="AB", dtype="fp16", k=135):
        p = Problem(384, 512, k, dtype, "rcr", (0, 0, 0))
        slots = 2 if staged else 0
        tile = Tile(2, 2, 2, 2, 16, bool(slots), 0, False, slots, 0, slots, 2, 2, "auto")
        graph = Graph(p, tile, Structure(staged, slots, int(bool(staged))))
        ir = lower_pipeline(p, tile, 2, graph=graph, order=graph.reference())
        analyze_resources(ir, self.hw)
        model = evaluate_pipeline(ir, self.hw)
        digest = schedule_digest(ir)
        ir["model_timing"] = timing_templates(ir, p, self.hw)
        self.assertEqual(schedule_digest(ir), digest)
        self.assertEqual(evaluate_pipeline(ir, self.hw), model)
        return ir, model

    def test_all_phases_and_clock_units(self):
        ir, model = self.pipeline()
        timing = ir["model_timing"]
        self.assertEqual(timing["unit"], "sclk")
        for phase, steps in ir["phases"].items():
            costs = timing["phases"][phase]
            self.assertEqual(len(costs), len(steps))
            for step, c in zip(steps, costs):
                self.assertGreaterEqual(c["ready_after"], c["span"])
                if step["op"].startswith("wait_"):
                    self.assertEqual(c["span"], 0)
                if step["op"] == "global_store":
                    self.assertGreaterEqual(c["ready_after"], c["services"]["显存写"])
        bound = model["coreloop"]["bound"]
        windows = {tuple(w["id"]): w for w in bound["windows"]}
        for i, step in enumerate(ir["phases"]["coreloop"][: len(windows)]):
            w = windows[tuple(step["id"])]
            for key in ("count", "span", "ready_after"):
                self.assertEqual(timing["phases"]["coreloop"][i][key], w[key])
        ir.update(macro_bound=bound, launch_contract={})
        html = render_web(serialize(ir))
        self.assertIn("function expandPipeline", html)
        self.assertNotIn("/* PIPELINE_TIMING */", html)
        self.assertNotIn("<script src=", html)

    @unittest.skipUnless(shutil.which("node"), "optional JS replay test uses Node.js")
    def test_finite_example_dependencies_overlap_and_tail(self):
        examples = [
            self.pipeline(staged, dtype, k)[0]
            for staged, dtype, k in [
                ("AB", "fp16", 135),
                ("B", "bf16", 71),
                ("", "fp32", 67),
                ("AB", "int8", 1),
            ]
        ]
        program = (HERE / "pipeline_timing.js").read_text() + (HERE / "test/check_timing.js").read_text()
        result = subprocess.run(
            ["node", "-e", program], input=json.dumps(examples), text=True, capture_output=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
