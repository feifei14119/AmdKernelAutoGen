"""Exercise the public tools without ROCm, a shell, or any executables on PATH."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import hardware
from requirements.audit import Snapshot
from requirements.sensitivity import stress

HERE = Path(__file__).resolve().parents[1]
SHAPE = "--mode peek-perf --mnk 576 768 640 --waves-per-tg 4".split()


class ProbeFeedback(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.source = self.root / "custom.json"
        self.raw = json.loads(hardware.PROFILE_PATH.read_bytes())
        self.captures = self.raw["captures"]
        self.base = self.raw["base_parameters"]

    def command(self, *args, audit=False, ok=True, stem="run", save=True):
        if save:
            self.source.write_text(json.dumps(self.raw))
        original = self.source.read_bytes() if self.source.exists() else None
        cmd = [sys.executable, "-B", HERE / ("hardware.py" if audit else "gemm_design.py")]
        cmd += ["audit"] if audit else SHAPE
        cmd += ["--profile", self.source, "--report", stem + ".md", *args]
        result = subprocess.run(
            cmd, cwd=self.root, capture_output=True, text=True, env=dict(os.environ, PATH="")
        )
        self.assertEqual(result.returncode, 0 if ok else 1, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(original, self.source.read_bytes() if self.source.exists() else None)
        self.assertIn("标定检查", (self.root / (stem + ".probe_requests.md")).read_text())
        report = json.loads((self.root / (stem + ".probe_requests.json")).read_bytes())
        if audit or not ok or "--check-profile" in args:
            self.assertFalse((self.root / (stem + ".json")).exists())
            self.assertFalse((self.root / (stem + ".md")).exists())
        return report

    def test_snapshot_equivalence_and_static_contract(self):
        snap = Snapshot(hardware.PROFILE_PATH)
        for k, v in hardware.load_profile(hardware.PROFILE_PATH).items():
            if k != "sources":
                self.assertEqual(snap.profile[k], v, k)
        result = self.command(audit=True)
        self.assertFalse(result["requests"])
        self.assertTrue(all(r["source"] for r in result["requirements"]))

    def test_dispatch_replay_and_invalid_evidence(self):
        values = self.captures["dispatch"]["samples"]["rows"][1]["process_medians"]
        values[:] = [4.0] * 5 + [5.0] * 4
        data = self.command(audit=True)
        x = next(r for r in data["requirements"] if r["field"] == "dispatch_us")
        self.assertEqual(x["value"], 4.0)
        self.assertIn("dispatch.samples", x["source"])
        values.pop()
        failures = self.command(audit=True, ok=False)["requests"]
        self.assertTrue(any(q["probe"]=="dispatch" and q["action"]=="collect_existing_probe" for q in failures))
        with self.assertRaisesRegex(ValueError, "dispatch"):
            hardware.resolve_profile(self.raw)

    def test_residency_source_and_missing_probe(self):
        self.base["lds_per_wgp"] = 65536
        self.base["lds_granule"] = 512
        data = self.command(audit=True)
        fields = {r["field"]: r for r in data["requirements"]}
        self.assertEqual(fields["lds_per_wgp"]["value"], 131072)
        self.assertEqual(fields["lds_granule"]["value"], 1024)
        self.assertEqual(fields["lds_per_block"]["source"], hardware.LDS_SOURCE)
        self.assertEqual(hardware.resolve_profile(self.raw)["lds_per_wgp"], 131072)
        del self.captures["lds_residency"]
        missing = self.command(audit=True, ok=False)["requests"]
        self.assertEqual({r["field"] for r in missing}, set(hardware.LDS_FIELDS))
        self.assertTrue(
            all(r["action"] == "collect_existing_probe" and r["priority"] == "P2" for r in missing)
        )
        direct = self.command("--data-path", "direct", "--check-profile")
        self.assertFalse(any(r["probe"] == "lds_residency" for r in direct["requests"]))

    def test_residency_bad_evidence_cannot_replace_capture(self):
        self.source.write_text(json.dumps(self.raw))
        original = self.source.read_bytes()
        capture = self.captures["lds_residency"]
        row = next(r for r in capture["samples"]["rows"] if r["bytes"] == 25604)
        row["peak_histograms"][0] = {"5": 48}
        with patch("hardware.collect_probe", return_value=capture) as collect:
            with self.assertRaisesRegex(ValueError, "不可复现"):
                hardware.update_capture(self.source, "lds_residency")
            collect.assert_called_once_with("lds_residency")
        self.assertEqual(self.source.read_bytes(), original)
        row["peak_histograms"] = [{"5": 48}] * 5
        with self.assertRaisesRegex(ValueError, "交叉验证"):
            hardware.resolve_profile(self.raw)
        missing = self.command(audit=True, ok=False)["requests"]
        self.assertTrue(any(r["kind"] == "invalid" and r["probe"] == "lds_residency" for r in missing))

    def test_bulk_diagnosis_and_text_only_capture(self):
        self.captures["gl1"] = {"report": ["old format"]}
        self.captures["lds"]["samples"]["barrier"] = self.captures["lds"]["samples"]["barrier"][:-2]
        self.captures["compute"]["samples"]["rows"][0]["acc_reuse_cycles"] = -1
        self.base["vgpr_limit"] = False
        result = self.command(audit=True, ok=False)
        missing = {r["field"]: r for r in result["requests"]}
        self.assertEqual(missing["gl1_read_GBs"]["action"], "extract_existing_capture")
        self.assertEqual(missing["acc_reuse_cycles.v_fma_f32"]["kind"], "invalid")
        self.assertTrue({"barrier_cycles.31", "barrier_cycles.32", "vgpr_limit"} <= missing.keys())

    def test_irrelevant_and_partial(self):
        self.captures["compute"]["samples"]["rows"][0].pop("acc_reuse_cycles")
        barriers = self.captures["lds"]["samples"]["barrier"]
        barriers.pop()
        data = self.command("--check-profile")
        self.assertEqual(data["summary"]["status"], "ok")
        barriers.pop(3)
        check = self.command("--check-profile", ok=False)
        self.assertEqual(check["summary"]["status"], "partial")
        partial = self.command("--evaluations", "4")
        self.assertEqual(partial["summary"], check["summary"])
        plan = json.loads((self.root / "run.json").read_bytes())
        self.assertTrue(plan["profile_check"]["coverage_limited"])
        self.assertEqual(
            plan["rejected_counts"]["profile_missing"], partial["summary"]["blocked_combinations"]
        )
        self.assertTrue(all(not c["tile"]["lds"] for c in plan["candidates"]))
        self.assertIn("scalar_read_GBs", partial["sensitivity"]["tests"])
        self.assertEqual(
            self.command("--data-path", "lds", ok=False, stem="bad")["summary"]["status"], "blocked"
        )

    def test_direct_needs_neither_lds_nor_cold_read(self):
        del self.captures["lds"]
        for field in (
            "lds_granule",
            "lds_per_block",
            "lds_per_wgp",
            "mall_bytes",
            "mall_read_GBs",
            "scalar_read_GBs",
            "dram_read_GBs",
        ):
            del self.base[field]
        del self.base["chase_cycles"]["LDS"]
        data = self.command("--data-path", "direct", "--cache", "gl2", stem="auto")
        self.assertEqual(data["summary"]["status"], "ok")
        self.assertFalse(any("lds" in r["field"] for r in data["requirements"]))
        self.raw["sensitivity_scenarios"] = {"cold": {"cache": "dram"}}
        check = self.command("--cache", "gl2", "--data-path", "direct", "--check-profile", ok=False)
        self.assertIn("scalar_read_GBs", [r["field"] for r in check["requests"]])

    def test_broken_input_or_no_matching_candidate(self):
        for text in (None, "{", "[]"):
            if text:
                self.source.write_text(text)
            result = self.command(ok=False, save=False)
            self.assertEqual(result["summary"]["status"], "blocked")
            self.assertIn("profile", result["diagnostics"])
        result = self.command("--tile-m", "17", ok=False)
        self.assertEqual(result["summary"]["status"], "no_candidates")
        self.assertEqual(result["summary"]["priorities"]["P0"], 0)

    def test_gl1_operating_point_and_unrelated_bandwidth_record(self):
        self.captures["gl1"]["samples"]["bw"]["working_set_B"] = 1024
        result = self.command("--check-profile", ok=False)
        item = next(r for r in result["requests"] if r["field"] == "gl1_read_GBs")
        self.assertEqual(item["priority"], "P0")
        self.assertEqual(item["conditions"], dict(working_set_KiB=128, width_B=16))
        self.assertEqual(item["kind"], "invalid")
        self.captures["gl1"]["samples"]["bw"]["working_set_B"] = 131072
        self.captures["bandwidth"] = {
            "samples": dict(
                device=self.captures["gl1"]["samples"]["device"],
                rows=[
                    dict(
                        engine="kernel",
                        threads=256,
                        align=0,
                        stride=16,
                        width=16,
                        group=[],
                        op="read",
                        bytes=4 << 20,
                    ),
                    dict(
                        engine="kernel",
                        threads=256,
                        align=0,
                        stride=16,
                        width=16,
                        group="gl2",
                        op="read",
                        bytes=4 << 20,
                        gbps=1234,
                    ),
                ],
            )
        }
        data = self.command("--check-profile")
        self.assertEqual(next(r["value"] for r in data["requirements"] if r["field"] == "gl2_read_GBs"), 1234)

    def test_incompatible_device_and_units(self):
        self.captures["gl1"]["samples"]["device"]["arch"] = "gfx942"
        self.captures["dependency"] = {"samples": dict(arch="gfx1100", wave=32, unit="ns")}
        result = self.command(ok=False)
        self.assertEqual(result["summary"]["status"], "blocked")
        self.assertIn("dependency", result["diagnostics"])
        self.assertIn("gl1", result["diagnostics"])

    def test_quality_quarantine_and_fallback(self):
        trace = self.captures["issue_trace"]["samples"]
        trace["quality"]["attempts"] = 0
        report = self.command("--evaluations", "3")
        self.assertEqual(report["summary"]["status"], "ok")
        req = next(r for r in report["requests"] if r["field"].startswith("wmma_tg_cycles.4."))
        self.assertIn(req["priority"], ("P1", "P2"))
        self.assertTrue(req["alternative"]["source"].startswith("captures.compute"))
        self.assertIn(req["sensitivity"], report["sensitivity"]["tests"])
        self.assertIn("issue_trace.4", report["diagnostics"])
        self.assertNotIn("issue_trace.8", report["diagnostics"])

    def test_stream_alternative_and_blocked_without_both(self):
        self.captures["lds"]["samples"]["stream"] = []
        data = self.command("--evaluations", "2", "--data-path", "lds")
        self.assertIn("lds_issue.instructions.read16.period", data["sensitivity"]["tests"])
        del self.captures["issue_trace"]
        failed = self.command("--check-profile", "--data-path", "lds", ok=False, stem="fail")
        self.assertEqual(failed["summary"]["status"], "blocked")

    def test_scenario_flips_and_crossing(self):
        hw = {"math": {"gap": 10}}

        def cost(ir, profile):
            return dict(model_Tops=100 / profile["math"]["gap"])

        with patch("requirements.sensitivity.evaluate_pipeline", side_effect=cost):
            result = stress(hw, "math.gap", {"a"}, {"a": 10, "b": 9.5}, {"a": {}}, "kernel")
        self.assertTrue(result["selection_sensitive"])
        lo, hi = result["pair_crossing"]["interval"]
        self.assertLessEqual(lo, 100 / 9.5)
        self.assertGreaterEqual(hi, 100 / 9.5)
        self.assertEqual(hw["math"]["gap"], 10)

    def test_output_cannot_clobber_input(self):
        path = self.root / "audit.probe_requests.json"
        path.write_text("bad")
        for cmd in ([HERE / "hardware.py", "audit"], [HERE / "gemm_design.py", *SHAPE, "--check-profile"]):
            result = subprocess.run(
                [sys.executable, "-B", *cmd, "--profile", path, "--report", "audit.md"],
                cwd=self.root,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_text(), "bad")
            self.assertFalse(path.with_suffix(".md").exists())
