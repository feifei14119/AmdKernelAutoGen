"""Offline regression for fair search and group handoff."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gemm_strategies import catalog_ranges, load_strategies
from scheduler.search import explore
from scheduler.space import Budget

HERE = Path(__file__).resolve().parents[1]


class CoverageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = self.root / "trial.json"

    def command(self, *args, success=True):
        cmd = [
            sys.executable,
            "-B",
            HERE / "gemm_design.py",
            "--mode",
            "peek-perf",
            "--wave-m",
            "32",
            "--wave-n",
            "16",
            "--tile-k",
            "16",
            "--tiles-per-round",
            "1",
            "--plan",
            self.plan,
            *args,
        ]
        proc = subprocess.run(
            cmd, text=True, capture_output=True, cwd=self.root, env=dict(os.environ, PATH="")
        )
        self.assertEqual(proc.returncode, 0 if success else 1, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        return proc

    def test_joint_overrides_and_group_winners(self):
        proc = self.command(
            "--waves-per-tg",
            "4",
            "8",
            "12",
            "--lds-buffers",
            "0",
            "1",
            "--vgpr-buffers",
            "1",
            "2",
            "--prefetch-tiles",
            "0",
            "1",
            "--coverage",
            "waves_per_tg",
            "lds_buffers",
            "--group-winners",
            "--structures",
            "1",
            "--evaluations",
            "6",
        )
        plan = json.loads(self.plan.read_bytes())
        groups = plan["automatic"]["coverage"]["groups"]
        self.assertEqual(len(groups), 6)
        self.assertTrue(all(g["legal"] == g["pool"] == 1 for g in groups))
        self.assertEqual({g["best"]["symbol"] for g in groups}, set(plan["validation_order"]))
        self.assertEqual(plan["validation"]["policy"], "group_winners")
        self.assertEqual(plan["strategy_dictionary"]["peek-perf"]["waves_per_tg"], [4, 8, 12])
        self.assertEqual(len(list(self.root.glob("*.pipeline.json"))), 6)
        self.assertIn("waves_per_tg=8", proc.stdout)
        self.assertIn("waves_per_tg=12", self.plan.with_suffix(".md").read_text())

    def test_default_wave_coverage_sweep_and_ties(self):
        self.command(
            "--search-space",
            HERE / "search_space/peak-4-8-12.json",
            "--evaluations",
            "6",
            "--sweep",
            "--representatives",
            "3",
        )
        plan = json.loads(self.plan.read_bytes())
        stats = plan["automatic"]["coverage"]
        self.assertEqual(stats["axes"], ["waves_per_tg"])
        self.assertEqual([g["legal"] for g in stats["groups"]], [2, 2, 2])
        self.assertTrue(all(r["assessment"]["ranks"]["nominal"] == 1 for r in plan["candidates"]))
        self.assertEqual(plan["validation"]["policy"], "nominal_representatives")

    def test_budget_and_empty_group_are_visible(self):
        args = "--waves-per-tg 4 8 12 --evaluations 2".split()
        proc = self.command(*args, success=False)
        self.assertIn("不足以覆盖 3", proc.stderr)
        self.assertFalse(self.plan.exists())
        request = self.plan.with_suffix(".probe_requests.json")
        self.assertEqual({g["status"] for g in json.loads(request.read_bytes())["search_groups"]}, {"budget"})
        self.command(*args, "--waves-m", "8", "--check-profile")
        groups = json.loads(request.read_bytes())["search_groups"]
        self.assertEqual([g["status"] for g in groups], ["no_match", "profile_checked", "no_match"])
        self.command(*args, "--waves-m", "8")
        groups = json.loads(self.plan.read_bytes())["automatic"]["coverage"]["groups"]
        self.assertEqual([g["status"] for g in groups], ["no_match", "scored", "no_match"])

    def test_fixed_multi_wave_and_correlated_ranges(self):
        custom = self.root / "ranges.json"
        rule = dict(
            mode="fixed",
            prefetch_tiles=[0],
            lds_buffers=[0],
            ranges=[dict(waves_per_tg=[4], wave_grid=[[2, 2]]), dict(waves_per_tg=[8], wave_grid=[[2, 4]])],
        )
        custom.write_text(json.dumps(dict(trial=rule)))
        rules = load_strategies(custom, overrides=dict(waves_per_tg=[4, 8, 12]))
        self.assertEqual([r["wave_grid"] for r in catalog_ranges(rules["trial"])], [[[2, 2]], [[2, 4]]])
        self.command(
            "--mode",
            "fixed",
            "--mnk",
            "512",
            "512",
            "640",
            "--strategies",
            custom,
            "--waves-per-tg",
            "4",
            "8",
            "12",
            "--evaluations",
            "2",
        )
        groups = json.loads(self.plan.read_bytes())["automatic"]["coverage"]["groups"]
        self.assertEqual([g["status"] for g in groups], ["scored", "scored", "no_match"])

    def test_retry_rejected_group_before_early_stop(self):
        attempts = []

        def evaluate(item, turn, parent):
            attempts.append(item)
            return None

        stop = explore([4, 8, 12, 4, 8, 12], Budget(structures=1, patience=1), evaluate, None, lambda x: x)
        self.assertEqual(attempts, [4, 8, 12, 4, 8, 12])
        self.assertEqual(stop, "pool_exhausted")
