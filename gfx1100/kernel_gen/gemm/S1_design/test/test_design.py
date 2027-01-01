"""Exercise the design CLI and capture reuse offline, including external dictionaries."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import hardware
from gemm_design import peak_dimensions
from gemm_pipeline import build_pipeline, resource_usage, schedule_digest

HERE = Path(__file__).resolve().parents[1]
CAPTURE = hardware.PROFILE_PATH


class DesignTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = self.root / "plan.json"
        self.report = self.root / "report.md"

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
            *args,
        ]
        run = subprocess.run(cmd, capture_output=True, text=True, cwd=self.root)
        if not success:
            self.assertNotEqual(run.returncode, 0)
            self.assertFalse(self.plan.exists() or self.report.exists())
            return
        self.assertEqual(run.returncode, 0, run.stderr)
        data = self.plan.read_bytes()
        self.assertIn(hashlib.sha256(data).hexdigest(), self.report.read_text())
        plan = json.loads(data)
        self.assertEqual(plan["plan_version"], 3)
        self.assertEqual(plan["profile"]["bound_revision"], 3)
        self.assertEqual(plan["design_order"], [r["symbol"] for r in plan["candidates"]])
        pipeline = json.loads(self.plan.with_suffix(".pipeline.json").read_text())
        self.assertEqual(pipeline["plan_sha256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(pipeline["symbol"], plan["design_order"][0])
        self.assertEqual(pipeline["macro_bound"], plan["candidates"][0]["model"]["coreloop"]["bound"])
        self.assertEqual(pipeline["order_role"], "reference_only")
        self.assertNotIn("steady_rounds", pipeline)
        self.assertEqual(pipeline["clocks"]["gfx_MHz"], plan["profile"]["clock_MHz"])
        self.assertEqual(pipeline["clocks"]["mem_MHz"], plan["profile"]["mem_clock_MHz"])
        html = self.report.with_suffix(".pipeline.html").read_text()
        embedded = html.split('id="pipeline">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(embedded), pipeline)
        return plan

    def test_capture_only_on_first_request(self):
        captures = json.loads(CAPTURE.read_text())["captures"]
        with patch.object(hardware, "collect_probe", side_effect=captures.__getitem__) as probe:
            path = hardware.ensure_capture(self.root)
            self.assertEqual(probe.call_count, len(hardware.PROBES))
            self.assertEqual(hardware.ensure_capture(self.root), path)
            self.assertEqual(probe.call_count, len(hardware.PROBES))
            self.assertEqual(list(self.root.iterdir()), [path])
            self.assertEqual(hardware.load_profile(path)["calibration"]["captures"], captures)

    def test_legacy_snapshot_points_to_probe_and_ensure_upgrades_only_missing_data(self):
        record = json.loads(CAPTURE.read_text())
        current = record["captures"]["gl1"]
        record["captures"]["gl1"] = {"report": ["old latency scan"]}
        path = self.root / CAPTURE.name
        path.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, "hardware.py gl1"):
            hardware.load_profile(path)
        with patch.object(hardware, "collect_probe", return_value=current) as probe:
            hardware.ensure_capture(self.root)
            probe.assert_called_once_with("gl1")
        self.assertEqual(hardware.load_profile(path)["gl1_read_GBs"], current["samples"]["bw"]["gbps"])

    def test_partial_refresh_preserves_other_probes_and_survives_failure(self):
        record = json.loads(CAPTURE.read_text())
        captures = record["captures"]
        missing = captures.pop("gl2")
        path = self.root / CAPTURE.name
        path.write_text(json.dumps(record))
        with patch.object(hardware, "collect_probe", return_value=missing) as probe:
            hardware.ensure_capture(self.root)
            probe.assert_called_once_with("gl2")
        saved = path.read_bytes()
        new_lds = json.loads(json.dumps(captures["lds"]))
        new_lds["samples"]["chip"]["gbps"] += 1
        with patch.object(hardware, "collect_probe", side_effect=[new_lds, ValueError("probe failed")]):
            with self.assertRaisesRegex(ValueError, "probe failed"):
                hardware.update_capture(path, "refresh")
        self.assertEqual(path.read_bytes(), saved)
        with patch.object(hardware, "collect_probe", return_value=new_lds) as probe:
            hardware.update_capture(path, "lds")
            probe.assert_called_once_with("lds")
        captures.update(lds=new_lds, gl2=missing)
        self.assertEqual(hardware.load_profile(path)["calibration"]["captures"], captures)

    def test_missing_latency_runs_only_its_own_probe(self):
        for name, field in (("lds", "lds_completion_cycles"), ("compute", "acc_reuse_cycles")):
            with self.subTest(probe=name):
                record = json.loads(CAPTURE.read_text())
                current = record["captures"][name]
                samples = current["samples"]
                if name == "lds":
                    samples["completion"].pop()
                else:
                    next(r for r in samples["rows"] if r["isa"] == "v_fma_f32").pop("acc_reuse_cycles")
                path = self.root / CAPTURE.name
                path.write_text(json.dumps(record))
                with self.assertRaisesRegex(ValueError, f"hardware.py {name}"):
                    hardware.load_profile(path)
                full = json.loads(CAPTURE.read_text())["captures"][name]
                with patch.object(hardware, "collect_probe", return_value=full) as probe:
                    hardware.ensure_capture(self.root)
                    probe.assert_called_once_with(name)
                self.assertEqual(hardware.load_profile(path)[field], hardware.load_profile(CAPTURE)[field])

    def test_combined_snapshot_replays_offline_and_upgrades_to_split_captures(self):
        record = json.loads(CAPTURE.read_text())
        profile = hardware.resolve_profile(record)
        captures = record["captures"]
        captures["dependency"] = {
            "samples": dict(
                arch="gfx1100",
                wave=32,
                unit="GFX cycles",
                lds_completion=profile["lds_completion_cycles"],
                acc_reuse=profile["acc_reuse_cycles"],
            )
        }
        captures["lds"]["samples"].pop("completion")
        for row in captures["compute"]["samples"]["rows"]:
            row.pop("acc_reuse_cycles", None)
        path = self.root / CAPTURE.name
        path.write_text(json.dumps(record))
        self.assertEqual(hardware.load_profile(path)["acc_reuse_cycles"], profile["acc_reuse_cycles"])
        full = json.loads(CAPTURE.read_text())["captures"]
        with patch.object(hardware, "collect_probe", side_effect=full.__getitem__) as probe:
            hardware.ensure_capture(self.root)
            self.assertEqual([args[0] for args, _ in probe.call_args_list], ["lds", "compute"])
        self.assertEqual(hardware.load_profile(path)["calibration"]["captures"], full)

    def test_peak_wave_counts_and_non_power_of_two_k(self):
        catalog = self.root / "waves.json"
        rules = json.loads((HERE / "scheduler/structures.json").read_text())
        rules["peek-perf"]["waves_per_tg"] = [4, 8, 12, 16]
        catalog.write_text(json.dumps(rules))
        plan = self.run_cli(
            "--strategies",
            catalog,
            "--mode",
            "peek-perf",
            "--wave-m",
            "32",
            "--wave-n",
            "16",
            "--tile-k",
            "48",
            "--data-path",
            "direct",
            "--tiles-per-round",
            "1",
            "--sweep",
            "--vgpr-buffers",
            "1",
            "--top-k",
            "all",
        )
        self.assertEqual(plan["search_size"], 18)
        self.assertEqual({r["model"]["waves"] for r in plan["candidates"]}, {4, 8, 12, 16})
        for row in plan["candidates"]:
            t = row["tile"]
            self.assertEqual((t["repeat_m"], t["repeat_n"], t["bk"]), (2, 1, 48))
            self.assertEqual(row["model"]["block_mnk"], [32 * t["waves_m"], 16 * t["waves_n"], 48])
            self.assertEqual(row["problem"]["k"], 960)
        dimensions, _ = peak_dimensions(
            plan["strategy_dictionary"]["peek-perf"],
            plan["problem"]["dtype"],
            plan["constraints"]["implementation"],
        )
        self.assertIn("每 TG 的 wave 数 4、8、12、16", dimensions)
        self.assertIn("TileK 为 48", dimensions)
        self.assertIn("tile_k=48", self.report.read_text())

    def test_peak_chooses_data_path_and_coreloop_k(self):
        peak = self.run_cli("--mode", "peek-perf", "--mnk", "576", "768", "640", "--candidates", "3")
        self.assertEqual(len(peak["candidates"]), 3)
        self.assertTrue(all(r["problem"] == peak["problem"] for r in peak["candidates"]))
        self.assertTrue({"0", "1", "4"} <= peak["best_by_buffers"].keys())
        row = peak["candidates"][0]
        self.assertEqual(row["score_us"], row["model"]["coreloop"]["us"])
        self.assertEqual(row["model"]["grid"], 48)
        for candidate in peak["candidates"]:
            self.assertEqual(peak["problem"]["k"], 20 * candidate["model"]["coreloop_k"])
        for candidate in peak["best_by_k"].values():
            self.assertEqual(candidate["problem"]["k"], 20 * candidate["coreloop_k"])
        report = self.report.read_text()
        self.assertIn("MEM CLK", report)
        self.assertNotIn("wave32", report)
        self.assertIn("| 显存读带宽（按整轮时间）", report)
        dram = row["model"]["coreloop"]["dram_chip"]
        self.assertIn(f"| MEM | {dram['mem_cycles']:,.1f} | {dram['ns']:,.1f} |", report)
        headings = [line for line in report.splitlines() if line.startswith("## ")]
        self.assertEqual(
            headings,
            [
                "## Algorithm · 算法依据",
                "## 硬件目标",
                "## 设计约束",
                "## 计算问题",
                "## 策略",
                "## 资源分析",
                "## 性能分析",
                "## HIP / ASM 验证队列",
            ],
        )
        for removed in ("按连续 TileK 流入估算", "一轮稳态耗时", "按阻塞发射的生产者拆分", "## 搜索空间"):
            self.assertNotIn(removed, report)
        self.assertEqual(row["model"]["resources"]["resident_waves_per_simd"], [1, 1])
        self.assertIn("| 驻留 wave / SIMD | 1 |", report)
        self.assertIn("| TG 总数 | 6 × 8 = 48 |", report)
        self.assertIn("| TG 轮数 / WGP | 1 轮 |", report)

    def test_resource_headroom_and_dispatch_rounds(self):
        profile = dict(wgp=4, simds_per_wgp=4, vgpr_limit=256, lds_per_block=65536)
        model = dict(
            waves=2,
            resident_blocks_per_wgp_est=2,
            vgpr_est=248,
            vgpr_rounded=264,
            lds_bytes=48300,
            lds_allocated_B=49152,
        )
        # Two WGPs idle, then exact capacity, then one TG past capacity.
        for grid, assigned, resident, waves, rounds in (
            (2, [0, 1], [0, 1], [0, 1], [0, 1]),
            (8, [2, 2], [2, 2], [1, 1], [1, 1]),
            (9, [2, 3], [2, 2], [1, 1], [1, 2]),
        ):
            with self.subTest(grid=grid):
                usage = resource_usage(dict(model, grid=grid), profile)
                self.assertEqual(usage["vgpr_remaining_per_lane"], 8)
                self.assertEqual(usage["lds_remaining_per_tg_B"], 16384)
                self.assertEqual(usage["assigned_tgs_per_wgp"], assigned)
                self.assertEqual(usage["resident_tgs_per_wgp"], resident)
                self.assertEqual(usage["resident_waves_per_simd"], waves)
                self.assertEqual(usage["tg_rounds_per_wgp"], rounds)

    def test_peak_top_k_across_shapes_and_user_constraints(self):
        rule = dict(
            mode="peek-perf",
            lds_buffers=[0, 1],
            prefetch_tiles=[0],
            vgpr_buffers=[1, 2],
            wave_grid=[[2, 2]],
            wave_repeat=[[1, 1], [2, 1]],
            bk=[16, 32],
            layouts=["rcr", "crc"],
            paddings=[[0, 0, 0], [3, 2, 1]],
        )
        catalog = self.root / "constrained.json"
        catalog.write_text(json.dumps({"trial": rule, "alias": rule}))
        plan = self.run_cli(
            "--mode",
            "peek-perf",
            "--strategies",
            catalog,
            "--top-k",
            "4",
            "--instruction",
            "v_wmma_f32_16x16x16_bf16",
            "--data-path",
            "direct",
            "--lds-buffers",
            "0",
            "--vgpr-buffers",
            "2",
            "--tiles-per-round",
            "1",
            "--wave-n",
            "16",
            "--waves-per-tg",
            "4",
            "--waves-m",
            "2",
            "--waves-n",
            "2",
            "--read-lead",
            "1",
            "--layout",
            "crc",
            "--pad",
            "3",
            "2",
            "1",
            "--tile-n",
            "32",
        )
        rows = plan["candidates"]
        self.assertEqual(len(rows), 4)
        self.assertEqual(plan["search_size"], 4)
        self.assertEqual(plan["strategy_counts"], {"trial": 4})
        rates = [row["model"]["coreloop"]["rate_Tops"] for row in rows]
        self.assertEqual(rates, sorted(rates, reverse=True))
        self.assertEqual(len({(r["problem"]["m"], r["problem"]["k"]) for r in rows}), 4)
        for row in rows:
            ir = build_pipeline(plan, "test", row["symbol"])
            self.assertEqual(ir["problem"]["k"], row["problem"]["k"])
            self.assertEqual(ir["problem"]["layout"], "crc")
            self.assertEqual(ir["problem"]["dtype"], "bf16")
            self.assertEqual(ir["problem"]["padding"], [3, 2, 1])
            self.assertEqual((ir["lds_slots"], ir["fragment_sets"]), (0, 2))
            self.assertEqual(schedule_digest(ir), row["schedule_sha256"])
            self.assertEqual(ir["resources"], row["model"]["resources"])

    def test_user_constraints_are_problem_properties(self):
        plan = self.run_cli(
            "--mnk", "513", "769", "257", "--dtype", "bf16", "--layout", "crc", "--pad", "3", "8", "5"
        )
        self.assertEqual(plan["problem"]["ld"], [516, 777, 518])
        self.assertFalse({"lds", "buffers", "prefetch", "bk", "strategy"} & plan["constraints"].keys())
        for option, value in (
            ("--mode", "full-lds"),
            ("--bk", "32"),
            ("--lds", "off"),
            ("--buffers", "2"),
            ("--prefetch", "1"),
            ("--strategy", "pipeline"),
        ):
            with self.subTest(option=option):
                cmd = [sys.executable, HERE / "gemm_design.py", "512", "512", "256", option, value]
                run = subprocess.run(cmd, capture_output=True, text=True, cwd=self.root)
                self.assertEqual(run.returncode, 2, run.stderr)


if __name__ == "__main__":
    unittest.main()
