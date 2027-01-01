"""Generated storage families, independent assignment and short/long ring reuse."""

import copy
import pytest
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gemm_pipeline import build_pipeline
from gemm_strategies import validate_rule
from scheduler.verifier import verify


class Portfolio(unittest.TestCase):
    def design(self, rule=None, *options):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        plan = root / "peak.json"
        args = [
            sys.executable,
            "-B",
            str(Path(__file__).resolve().parents[1] / "gemm_design.py"),
            "--mode",
            "peek-perf",
            "--portfolio",
            "--plan",
            str(plan),
        ]
        if rule:
            catalog = root / "custom.json"
            catalog.write_text(json.dumps({"custom": rule}))
            args += ["--search-space", str(catalog)]
        done = subprocess.run([*args, *options], text=True, capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.source = plan
        return json.loads(plan.read_text())

    def test_default_path_coverage(self):
        p = self.design()
        self.assertEqual(p["validation_order"], p["design_order"])
        self.assertEqual(p["validation"]["policy"], "portfolio")
        coverage = p["automatic"]["coverage"]
        self.assertEqual(coverage["attempts"], coverage["eligible_before_budget"])
        self.assertEqual(p["automatic"]["stop"], "pool_exhausted")
        self.assertEqual(p["objective"], "steady")
        self.assertEqual(p["profile"]["cache_scenario"], "dram")
        self.assertEqual(len(p["validation_order"]), 2)
        self.assertTrue(all(c["assessment"]["ranks"]["nominal"] == 1 for c in p["candidates"]))
        from scheduler.artifacts import extract
        from scheduler.selection import portfolio_representatives
        index = json.loads(self.source.with_suffix(".candidates.json").read_bytes())
        reps = portfolio_representatives(index["candidates"])
        self.assertEqual(len(reps), 12)
        family = set()
        for rep in reps:
            cid = rep["id"]
            ir = build_pipeline(extract(self.source, cid), "a" * 64, cid)
            bm, bn, bk = ir["block_mnk"]
            self.assertEqual((ir["rounds"], bk, ir["grid"], ir["waves_per_tg"]), (20, 32, 48, 4))
            self.assertEqual(ir["launch_contract"]["ld_multiple"], [8, 8, 1])
            family.add((ir["staged"], ir["lds_slots"], bm, bn, ir["fragment_sets"]))
            if ir["staged"] == "AB":
                offsets = {step["id"][1] for step in ir["phases"]["coreloop"] if step["op"] == "ds_write"}
                self.assertEqual(offsets, {ir["lds_slots"] // 2})
            if ir["staged"] in ("A", "B"):
                self.assertEqual(ir["resources"]["lds_bytes"], 128 * (bm if ir["staged"] == "A" else bn))
            if bm == bn == 128:
                self.assertEqual(ir["fragment_depths"], {"A": [2] * 4, "B": [2, 2, 2, 1]})
                self.assertEqual(ir["resources"]["vgpr_est"], 256)
                for sub in range(2):
                    parts = [s for s in ir["phases"]["coreloop"] if s["op"] == "wmma" and s["id"][2] == sub]
                    self.assertEqual([s["count"] for s in parts], [12, 4])
                    self.assertEqual(parts[-1]["acc_indices"], [3, 7, 11, 15])
        self.assertEqual(
            family,
            {
                ("AB", 2, 96, 96, 2),
                ("AB", 4, 96, 96, 2),
                ("A", 2, 96, 96, 2),
                ("B", 2, 96, 96, 2),
                ("", 0, 96, 96, 3),
                ("", 0, 96, 160, 2),
                ("", 0, 96, 96, 2),
                ("", 0, 160, 64, 3),
                ("A", 2, 128, 96, 2),
                ("B", 2, 96, 128, 2),
                ("", 0, 128, 128, 2),
            },
        )

    def test_custom_depths(self):
        d = {"A": [1, 4], "B": [3, 2, 1]}
        rule = dict(
            mode="peek-perf",
            wave_grid=[[2, 2]],
            bk=[32],
            wave_repeat=[[2, 3]],
            vgpr_buffers=[4],
            prefetch_tiles=[0],
            lds_buffers=[0],
            paths=[""],
            stagger=[0],
            fragment_depths=[d],
        )
        p = self.design(rule)
        r = p["candidates"][0]
        ir = r["frozen_ir"]
        self.assertEqual(ir["fragment_depths"], d)
        self.assertEqual(ir["resources"]["vgpr_est"], 144)
        self.assertEqual(r["model"]["coreloop"]["ir_work"]["loaded_k"], [32, 32])
        for step in ir["phases"]["coreloop"]:
            if step["op"] == "global_load":
                self.assertEqual(step["usage"]["vgpr_write_max"], 8)
                self.assertEqual(step["access"]["width_B"], 16)
        corrupt = copy.deepcopy(ir)
        corrupt["fragment_depths"]["A"][0] = 2
        with self.assertRaises(ValueError):
            verify(corrupt)
        corrupt = copy.deepcopy(ir)
        corrupt["phases"]["prologue"][1]["dst"] = ["Vfrag_A[3][0]"]
        with self.assertRaises(ValueError):
            verify(corrupt)
        for bad in ([], [{"A": [0], "B": [2]}], ["late_C"]):
            with self.assertRaises(ValueError):
                validate_rule("custom", dict(rule, fragment_depths=bad))


def test_overlapped_transfer_cost():
    from scheduler.model import Node, periodic, transfer_metrics

    def solve(serial):
        a, b, c = ("load_A", 0, 0), ("read_B", 0, 0), ("acc", 0, 0)
        group = [
            Node(a, "global_load", 1, {("read_B", -1, 0): False} if serial else {}, 1, 40, 0, {"L2": 40}),
            Node(b, "ds_read", 1, {a: False} if serial else {}, 1, 30, 0, {"LDS": 30}),
            Node(c, "wmma", 1, {("load_A", -1, 0): False, ("read_B", -1, 0): False},
                 100, 100, 1, {"计算": 100}),
        ]
        return transfer_metrics(group, 1, 1, periodic(group, 1, 1))

    parallel, serial = solve(False), solve(True)
    assert parallel["math_fraction"] == serial["math_fraction"] == 1
    assert parallel["uncovered_cycles"] == serial["uncovered_cycles"] == 0
    assert parallel["transfer_pressure"] == pytest.approx(0.4)
    assert serial["transfer_pressure"] == pytest.approx(0.7)
