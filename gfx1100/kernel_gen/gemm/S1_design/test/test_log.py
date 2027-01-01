"""Offline tests for the optional design decision log (off by default)."""

import gzip
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import hardware

HERE = Path(__file__).resolve().parents[1]
CAPTURE = hardware.PROFILE_PATH

RULE = dict(
    mode="peek-perf",
    lds_buffers=[2, 8],
    prefetch_tiles=[1, 4],
    vgpr_buffers=[1, 2],
    tiles_per_round=[1, 2],
    bk=[16, 128],
    wave_grid=[[2, 2], [4, 4]],
    wave_repeat=[[1, 1], [8, 8]],
    paths=["AB", "A"],
)


class LogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = self.root / "plan.json"
        self.report = self.root / "report.md"
        catalog = self.root / "rules.json"
        catalog.write_text(json.dumps({"probe": RULE}))
        self.catalog = catalog

    def run_cli(self, *args, success=True):
        cmd = [
            sys.executable,
            HERE / "gemm_design.py",
            "--profile",
            CAPTURE,
            "--plan",
            self.plan,
            "--report",
            self.report,
            "--mode",
            "peek-perf",
            "--strategies",
            self.catalog,
            "--candidates",
            "2",
            *args,
        ]
        run = subprocess.run(cmd, capture_output=True, text=True, cwd=self.root)
        if success:
            self.assertEqual(run.returncode, 0, run.stderr)
        else:
            self.assertNotEqual(run.returncode, 0)
        return run

    def read_log(self, path):
        with gzip.open(path, "rt", encoding="utf-8") as stream:
            return [json.loads(line) for line in stream]

    def test_default_has_no_log_and_logging_preserves_plan(self):
        self.run_cli()
        self.assertEqual(list(self.root.glob("*.trace.jsonl.gz")), [])
        self.assertEqual(list(self.root.glob("*.trace.summary.json")), [])
        plain = self.plan.read_bytes()
        run = self.run_cli("--log", str(self.root / "decisions"))
        self.assertEqual(self.plan.read_bytes(), plain)
        self.assertIn("Log ", run.stdout)

    def test_log_records_every_decision_stage(self):
        log = self.root / "decisions"
        self.run_cli("--prefetch-tiles", "1", "--log", str(log))
        path = Path(str(log) + ".trace.jsonl.gz")
        rows = self.read_log(path)
        self.assertTrue(rows)
        self.assertEqual([row["id"] for row in rows], list(range(1, len(rows) + 1)))
        stages = {row["stage"] for row in rows}
        self.assertIn("search_space", stages)
        self.assertIn("pipeline_resources", stages)
        self.assertIn("performance", stages)
        for row in rows:
            self.assertIn("decision", row)
            if row["stage"] == "pipeline_resources":
                self.assertGreater(row["count"], 0)
            if row["stage"] == "performance":
                for key in ("rank", "rate_Tops", "cycles", "tile", "objective", "candidate"):
                    self.assertIn(key, row)
        plan = json.loads(self.plan.read_text())
        selected = [row for row in rows if row["decision"] == "selected"]
        self.assertEqual(len(selected), len(plan["candidates"]))
        performance = [row for row in rows if row["stage"] == "performance"]
        self.assertEqual(len(performance), plan["search_size"])
        self.assertEqual(performance[0]["rank"], 1)
        self.assertEqual(performance[0]["decision"], "selected")
        summary = json.loads(Path(str(log) + ".trace.summary.json").read_text())
        self.assertEqual(summary["records"], len(rows))
        self.assertEqual(summary["stages"]["performance"], plan["search_size"])
        self.assertEqual(summary["decisions"]["performance/selected"], len(plan["candidates"]))

    def test_log_auto_destination_matches_report_dir(self):
        self.run_cli("--log")
        logs = list(self.root.glob("*.trace.jsonl.gz"))
        self.assertEqual(len(logs), 1)
        self.assertTrue(self.read_log(logs[0]))
        self.assertEqual(len(list(self.root.glob("*.trace.summary.json"))), 1)

    def test_custom_gzip_suffix(self):
        log = self.root / "trial.gz"
        self.run_cli("--log", log)
        self.assertTrue(self.read_log(log))
        self.assertTrue((self.root / "trial.trace.summary.json").exists())

    def test_zero_stagger_in_plan_and_log(self):
        log = self.root / "zero.gz"
        self.run_cli("--stagger", "0", "--dtype", "int8", "--cache", "gl2", "--log", log)
        plan = json.loads(self.plan.read_text())
        self.assertEqual(plan["constraints"]["implementation"]["stagger"], 0)
        self.assertTrue(all(r["tile"]["stagger"] == 0 for r in plan["candidates"]))
        rows = [r for r in self.read_log(log) if r["stage"] == "performance"]
        self.assertEqual(len(rows), plan["search_size"])
        self.assertTrue(all(r["tile"]["stagger"] == 0 for r in rows))
        self.assertIn("TOPS", self.report.read_text())
        self.assertNotIn("TFLOP/s", self.report.read_text())

    def test_summary_cannot_overwrite_plan(self):
        self.plan = self.root / "case.trace.summary.json"
        self.plan.write_text("keep")
        result = self.run_cli("--log", self.root / "case.trace.jsonl.gz", success=False)
        self.assertIn("日志", result.stderr)
        self.assertEqual(self.plan.read_text(), "keep")
        self.assertFalse(self.report.exists())
