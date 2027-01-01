"""CPU-only end-to-end handoff tests. All event and ATT samples below are synthetic."""

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from contract import load_candidate
from design_artifacts import publish_files
from gemm_pipeline import build_pipeline

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from S3_asm import validate
from S3_asm import bench, gap


def command(*args):
    return subprocess.run([str(x) for x in args], capture_output=True, text=True, cwd=ROOT)


def samples(c):
    keys = (
        "plan_sha256",
        "semantic_sha256",
        "symbol",
        "kernel_symbol",
        "problem",
        "shape_overridden",
        "output_type",
    )
    co = dict(
        **{k: c[k] for k in keys},
        device="mock:gfx1100",
        code_object_sha256="b" * 64,
        launch={k: c[k] for k in ("grid", "threads", "lds")},
        compiled=dict(
            group_segment_fixed_size=c["lds"],
            wavefront_size=32,
            vgpr_count=242,
            sgpr_count=34,
            private_segment_fixed_size=0,
            vgpr_spill_count=0,
            sgpr_spill_count=0,
        ),
    )
    p = c["problem"]
    v = dict(
        co,
        step="verify",
        verification=dict(mode="full", verified_outputs=p["m"] * p["n"], passed=True, padding_elements=0),
    )
    b = dict(
        co,
        step="bench",
        model=c["model"],
        device_props=dict(wgp=48, gfx_clock_khz=2482000, mem_clock_khz=1249000),
        measured=dict(
            ms=[0.009, 0.011, 0.010],
            rounds=3,
            repeats=50,
            median_us=10,
            rate_Tops=2 * p["m"] * p["n"] * p["k"] / 10e6,
            hip_active_blocks_per_mp=1,
        ),
    )
    t = dict(
        co, step="ttrace", att=dict(complete_waves=1, mean_wave_cycles=512, directory="mock", wait_sites=[])
    )
    return v, b, t


class Handoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        cls.plan = cls.base / "peak.json"
        cls.search = [
            sys.executable,
            "-B",
            "S1_design/gemm_design.py",
            "--mode",
            "peek-perf",
            "--mnk",
            576,
            768,
            640,
        ]
        result = command(*cls.search, "--representatives", 4, "--plan", cls.plan)
        if result.returncode:
            raise ValueError(result.stderr)
        cls.data = json.loads(cls.plan.read_bytes())
        cls.c = load_candidate(cls.plan)
        cls.batch = [sys.executable, "-B", "S3_asm/validate.py", cls.plan, "--out-dir", cls.base]

    def test_knowledge_handoff_and_legacy_default(self):
        data = copy.deepcopy(self.data)
        row = data["candidates"][0]
        self.assertNotIn("epilogue_choices", self.c)
        self.assertEqual(self.c["knowledge_review"], row["knowledge_review"])
        path = self.base / "knowledge.json"
        row["knowledge_review"]["direct_output"]["status"] = "gap"
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "Knowledge"):
            load_candidate(path)
        del data["knowledge_manifest"], data["automatic"]["knowledge_sha256"]
        for candidate in data["candidates"]:
            del candidate["knowledge_review"]
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "Knowledge"):
            load_candidate(path)
        data["schema_version"] = 1
        path.write_text(json.dumps(data))
        old = load_candidate(path)
        self.assertNotIn("knowledge_review", old)
        self.assertEqual(old["symbol"], self.c["symbol"])
        self.assertEqual(old["semantic_sha256"], self.c["semantic_sha256"])
        row["epilogue_choices"] = [dict(policy="serial", eligible=True)]
        path.write_text(json.dumps(data))
        self.assertEqual(load_candidate(path)["epilogue_choices"], row["epilogue_choices"])
        row["epilogue_choices"][0]["eligible"] = False
        path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "写回策略"):
            load_candidate(path)

    def test_matched_knowledge_options_follow_frozen_ir(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "controls.json"
            result = command(sys.executable, "-B", "S1_design/gemm_design.py", "--mode", "peek-perf",
                             "--portfolio", "--synthesize", 2,
                             "--materialize-seeds", "--wave-m", 32, "--wave-n", 16,
                             "--tile-k", 16, "--waves-per-tg", 4, "--lds-buffers", 0, 2,
                             "--prefetch-tiles", 0, 2, "--evaluations", 8, "--wave-pair-lds",
                             "--inst-prefetch-distance", 2, "--pre-shuffle", "--plan", path)
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(path.read_bytes())
            rows = {r["symbol"]: r for r in plan["candidates"]}
            for parent, matched in plan["automatic"]["coverage"]["pre_shuffle"].items():
                self.assertEqual(set(matched), {"A", "B", "AB"})
                for side, symbol in matched.items():
                    key = plan["knowledge_manifest"]["controls"]["pre_shuffle"][side]
                    self.assertEqual(rows[parent]["knowledge_review"][key]["evidence"]["control"], symbol)
                    self.assertEqual(rows[symbol]["knowledge_review"][key]["status"], "represented")
            for row in rows.values():
                checks = row["knowledge_review"]
                self.assertEqual(checks["wave_pair_lds"]["status"] == "represented",
                                 "lds_pair_axis" in row["frozen_ir"])
                self.assertEqual(checks["instruction_prefetch"]["evidence"]["distance"], 2)
                self.assertEqual(checks["gl2_prefetch"]["status"], "gap")
            self.assertIn("Knowledge · 交接策略核对", path.with_suffix(".md").read_text())

    def test_fixed_wave_local_lds_writeback_controls(self):
        from gemm_pipeline import analyze_resources
        from scheduler.artifacts import extract

        path = self.base / "wide.json"
        # 48 TGs keep the reference schedule visible above the aggregate throughput bound.
        result = command(sys.executable, "-B", "S1_design/gemm_design.py", 256, 384, 640, "--layout", "rcr",
                         "--portfolio", "--synthesize", 2, "--materialize-seeds",
                         "--wave-m", 32, "--wave-n", 16, "--tile-k", 16,
                         "--waves-per-tg", 4, "--lds-buffers", 0, 2, "--prefetch-tiles", 0, 2,
                         "--evaluations", 8, "--wave-pair-lds", "--pre-shuffle",
                         "--plan", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(path.read_bytes())
        candidates = plan["candidates"]
        self.assertNotIn("n_permutation", plan["constraints"])
        stats = plan["automatic"]["coverage"]
        matched, budget = stats["product_controls"], stats["control_budget"]
        self.assertEqual(budget["materialized"], budget["cores"] + len(matched))
        self.assertEqual(budget["materialized"] + budget["uncovered"] + budget["excluded"], budget["combinations"])
        self.assertTrue(all(m["parent"] in plan["validation_order"] for m in matched.values()))
        self.assertEqual({row["frozen_ir"].get("inst_prefetch_distance") for row in candidates},
                         {None, 1, 2, 3})
        variants = [row for row in candidates if "writeback" in row["frozen_ir"]]
        self.assertEqual({row["frozen_ir"]["writeback"]["width_B"] for row in variants}, {4, 8, 16})
        self.assertTrue(any("inst_prefetch_distance" in row["frozen_ir"] for row in variants))
        self.assertTrue(any("writeback" not in row["frozen_ir"] for row in candidates))
        for row in variants:
            ir = row["frozen_ir"]
            wb = ir["writeback"]
            res = ir["resources"]
            self.assertEqual(wb["scratch_B"], ir["waves_per_tg"] * wb["fragments_per_pass"]
                             * wb["fragment_stride_B"])
            total = (wb["passes"]-1)*wb["fragments_per_pass"] + (wb["tail_fragments"] or wb["fragments_per_pass"])
            self.assertEqual(total * 1024 * ir["waves_per_tg"],
                             ir["phases"]["epilogue"][0]["access"]["payload_B"])
            self.assertEqual(ir["phases"]["epilogue"][0]["access"]["width_B"], wb["width_B"])
            self.assertEqual(res["lds_bytes"], max(res["input_lds_B"], wb["scratch_B"]))
            self.assertEqual(row["knowledge_review"]["lds_output"]["status"], "represented")
            self.assertEqual(row["knowledge_review"]["vector_output"]["status"] == "represented",
                             wb["width_B"] > 4)
            multiple = wb["width_B"] // 4
            c = load_candidate(path, row["symbol"], padding_override=[0, 0, multiple])
            self.assertEqual(c["writeback"], wb)
            self.assertEqual(c["launch_contract"]["ld_multiple"][2], multiple)
            if multiple > 1:
                with self.assertRaisesRegex(ValueError, "对齐"):
                    load_candidate(path, row["symbol"], padding_override=[0, 0, multiple-1])
        from contract import validate_plan
        # The reference macro schedule must add time beyond the optimistic
        # chain even after accounting for the entire output uncertainty.
        self.assertTrue(any(
            c["model"]["launch"]["kernel_interval"]["estimate"]
            - c["model"]["launch"]["kernel_interval"]["lower"]
            > c["model"]["launch"]["epilogue_interval"]["estimate"]
            - c["model"]["launch"]["epilogue_interval"]["lower"] + 1e-6
            for c in candidates))
        for candidate in candidates:
            launch = candidate["model"]["launch"]
            phases = launch["phase_cycles"]
            self.assertAlmostEqual(launch["chain_cycles"], sum(phases.values())-2*phases["overlap"])
            self.assertEqual(phases["epilogue"], launch["epilogue_interval"]["estimate"])
            serial = launch["drained_reference_cycles"]
            whole = launch["kernel_interval"]
            self.assertLessEqual(whole["lower"], whole["estimate"])
            self.assertLessEqual(whole["estimate"], whole["upper"])
            self.assertFalse(whole["certified"])
            self.assertGreaterEqual(whole["upper"], serial["coreloop"] + serial["epilogue"])
        tampered = copy.deepcopy(plan)
        tampered["candidates"][0]["assessment"]["kernel_interval"]["upper"] = 0
        with self.assertRaisesRegex(ValueError, "区间"):
            validate_plan(tampered)
        tampered = copy.deepcopy(plan)
        target = next(r for r in tampered["candidates"] if "control_parent" in r["assessment"])
        coverage = tampered["automatic"]["coverage"]
        pair = coverage["product_controls"][target["symbol"]]
        other = next(r["symbol"] for r in candidates if r["symbol"] not in (target["symbol"], pair["parent"]))
        target["assessment"]["control_parent"] = pair["parent"] = other
        with self.assertRaisesRegex(ValueError, "单因素"):
            validate_plan(tampered)
        restored = extract(path, row["symbol"])
        self.assertEqual(restored["candidates"][0]["frozen_ir"]["writeback"], wb)
        wb["scratch_B"] //= 2
        with self.assertRaisesRegex(ValueError, "写回几何"):
            analyze_resources(ir, plan["profile"])

    def test_fixed_product_defaults_to_steady_leaders(self):
        path = self.base / "steady-product.json"
        result = command(sys.executable, "-B", "S1_design/gemm_design.py", 576, 768, 640,
                         "--layout", "rcr", "--portfolio", "--synthesize", 2, "--materialize-seeds",
                         "--wave-m", 32, "--wave-n", 16, "--tile-k", 16, "--waves-per-tg", 4,
                         "--lds-buffers", 0, 2, "--prefetch-tiles", 0, 2,
                         "--evaluations", 8, "--plan", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(path.read_bytes())
        self.assertEqual(plan["objective"], "steady")
        self.assertTrue(plan["automatic"]["coverage"]["peak_only"])
        self.assertTrue(plan["validation_order"])
        for row in plan["candidates"]:
            self.assertEqual(row["assessment"]["ranks"]["nominal"], 1)
            self.assertEqual(row["score_Tops"], row["model"]["coreloop"]["rate_Tops"])

    def test_fixed_product_uses_kernel_and_admits_only_complete_tiles(self):
        path = self.base / "fixed-product.json"
        result = command(sys.executable, "-B", "S1_design/gemm_design.py", 576, 768, 640,
                         "--objective", "kernel",
                         "--layout", "rcr", "--portfolio", "--synthesize", 2, "--materialize-seeds",
                         "--wave-m", 32, "--wave-n", 16, "--tile-k", 16, "--waves-per-tg", 4,
                         "--lds-buffers", 0, 2, "--prefetch-tiles", 0, 2,
                         "--evaluations", 8, "--plan", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        plan = json.loads(path.read_bytes())
        self.assertEqual(plan["objective"], "kernel")
        self.assertTrue(all(row["model"]["full_tiles"] for row in plan["candidates"]))
        self.assertTrue(all(row["score_us"] == row["model"]["model_us"] for row in plan["candidates"]))
        costs = [row["score_us"] for row in plan["candidates"]]
        self.assertEqual(costs[0], min(costs))
        budget = plan["automatic"]["coverage"]["control_budget"]
        self.assertEqual(budget["materialized"], len(costs))
        self.assertEqual(budget["excluded"], 0)

    def test_diversity_from_full_index(self):
        rows = self.data["candidates"]
        self.assertEqual(len(rows), 4)
        self.assertEqual(self.data["validation_order"], self.data["design_order"])
        self.assertEqual({r["tile"]["lds_buffers"] for r in rows}, {1, 2, 3, 4})
        for i, row in enumerate(rows):
            self.assertEqual(row["assessment"]["ranks"]["nominal"], 1)
            prefix = "" if i == 0 else "." + row["symbol"]
            pipe = json.loads(self.plan.with_suffix(prefix + ".pipeline.json").read_bytes())
            self.assertEqual(pipe["symbol"], row["symbol"])
            self.assertEqual(pipe["plan_sha256"], self.c["plan_sha256"])
            self.assertTrue(self.plan.with_suffix(prefix + ".pipeline.html").exists())
            self.assertEqual(load_candidate(self.plan, row["symbol"])["problem"], row["problem"])

    def test_no_filler_or_top_eight_cutoff(self):
        dest = self.base / "all.json"
        res = command(*self.search, "--representatives", 1000, "--plan", dest)
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(dest.read_bytes())
        self.assertGreater(len(data["validation_order"]), 8)
        self.assertEqual(data["validation"]["nominal_ties"], len(data["validation_order"]))
        self.assertTrue(all(x["assessment"]["ranks"]["nominal"] == 1 for x in data["candidates"]))
        self.assertIn("数量不足", res.stdout)

    def test_only_current_frozen_plans(self):
        for path, value in [
            (("plan_version",), 2),
            (("automatic", "algorithm"), "invalid"),
            (("candidates", 0, "kernel_symbol"), "foreign"),
            (("candidates", 0, "launch_contract", "shape"), "native_only"),
            (("candidates", 0, "model", "timing_basis"), "invalid"),
            (("candidates", 0, "schedule_sha256"), "0" * 64),
            (("profile", "clock_MHz"), 2000),
            (("profile_check", "status"), "blocked"),
            (("validation_order",), []),
        ]:
            d = copy.deepcopy(self.data)
            target = d
            for k in path[:-1]:
                target = target[k]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                build_pipeline(d, "bad")

    def test_launcher_guards(self):
        for dims, pads in [
            ((97, 96, 32), None),
            ((96, 95, 32), None),
            ((96, 96, 0), None),
            ((96, 96, 16), None),
            ((96, 96, 33), None),
            ((96, 96, 32), (1, 0, 0)),
            ((96, 96, 32), (0, 1, 0)),
            ((96, 96, 32), (0, 0, 2**31 - 1)),
            ((96 * 1000000, 96, 32), None),
            ((96, 96, 32 * 1000000), None),
        ]:
            with self.subTest(dims=dims, pads=pads), self.assertRaises(ValueError):
                load_candidate(self.plan, None, dims, pads)
        with self.assertRaises(ValueError):
            load_candidate(self.plan, self.c["symbol"] + "=different")
        for k in (32, 64, 96, 8192):
            launch = load_candidate(self.plan, None, (96, 192, k), (8, 16, 3))
            self.assertTrue(launch["shape_overridden"])
            self.assertEqual(launch["problem"]["ld"], [k + 8, k + 16, 195])
            self.assertEqual(launch["grid"], 2)

    def test_reject_before_gpu_or_compiler(self):
        for cmd in [["S2_hip/run.sh"], *[["S3_asm/run.sh", s] for s in ("verify", "bench", "ttrace")]]:
            result = command(*cmd, self.plan, "--mnk", 96, 96, 16)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("整块", result.stderr)

    def test_native_edge_plan(self):
        dest = self.base / "edge.json"
        res = command(
            sys.executable, "-B", "S1_design/gemm_design.py", 97, 99, 33, "--plan", dest, "--evaluations", 10
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(load_candidate(dest)["launch_contract"]["shape"], "native_only")
        with self.assertRaises(ValueError):
            load_candidate(dest, None, (96, 96, 32))

    def test_gap_matches_only_measured_static_lds_control(self):
        c = next(load_candidate(self.plan, r["symbol"]) for r in self.data["candidates"]
                 if r["model"]["lds_bytes"] == 24576)
        v, b, t = samples(c)
        self.assertIsNone(gap.analyze(c, v, b, t)["reference"]["lds_residency_control"])
        for item in (v, b, t):
            item["compiled"]["vgpr_count"] = 248
        r = gap.analyze(c, v, b, t)
        self.assertEqual(r["reference"]["lds_residency_control"]["peak_tg_per_wgp"], 5)
        self.assertIn("独立探针", gap.markdown(r))

    def test_gap_identity_and_measurements(self):
        v, b, t = samples(self.c)
        r = gap.analyze(self.c, v, b, t)
        self.assertAlmostEqual(r["gap"]["attainment"], self.c["model"]["model_us"] / 10)
        self.assertIn("单轮稳态", gap.markdown(r))
        for key, value in (
            ("symbol", "other"),
            ("plan_sha256", "a" * 64),
            ("problem", {}),
            ("kernel_symbol", "other"),
            ("code_object_sha256", "a" * 64),
            ("shape_overridden", True),
            ("device", "other"),
            ("verification", dict(v["verification"], mode="sample")),
            ("launch", {}),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                gap.analyze(self.c, dict(v, **{key: value}), b, t)
        with self.assertRaises(ValueError):
            gap.analyze(self.c, v, dict(b, measured=dict(b["measured"], median_us=1)), t)

    def test_att_sites_and_keep_existing_files(self):
        path = self.base / "att"
        path.mkdir()
        (path / "rocprof.log").write_text("preserve")
        self.assertNotEqual(bench.prepare_ttrace_dir(path, "test", self.base), path)
        rows = [
            ["s_load_b32", 0, 1],
            ["s_waitcnt lgkmcnt(0)", 0, 2],
            ["ds_read_b128", 0, 3],
            ["s_waitcnt lgkmcnt(0)", 0, 4],
        ]
        (path / "code.json").write_text(json.dumps(dict(code=rows)))
        wave = dict(begin=1, end=200, instructions=[[0, 0, 4, 0, 2], [0, 0, 40, 0, 4]])
        (path / "se0_wv1.json").write_text(json.dumps(dict(num_insts=2, num_stitched=2, wave=wave)))
        att = bench.parse_att_directory(path)
        self.assertEqual([(s["line"], s["stall_cycles"]) for s in att["wait_sites"]], [(4, 40), (2, 4)])

    def test_batch_and_report(self):
        dry = command(*self.batch, "--stage", "all", "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertEqual(len(dry.stdout.splitlines()), 6 * len(self.data["validation_order"]))
        root = self.base / self.c["plan_sha256"]
        self.assertFalse(root.exists())
        for i, s in enumerate(self.data["validation_order"]):
            folder = root / s
            folder.mkdir(parents=True)
            for sample in samples(load_candidate(self.plan, s)):
                (folder / (sample["step"] + ".json")).write_text(json.dumps(sample))
            if not i:
                res = command(*self.batch, "--stage", "report")
                self.assertNotEqual(res.returncode, 0)
                self.assertTrue((folder / "gap.md").exists())
                self.assertIn("未完成", (root / "comparison.md").read_text())
        res = command(*self.batch, "--stage", "report")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual((root / "comparison.md").read_text().count("/gap.md"), 4)
        args = [x for step in ("verify", "bench", "ttrace") for x in ("--" + step, folder / (step + ".json"))]
        result = command(
            "S3_asm/run.sh", "report", self.plan, "--kernel", s, *args, "--output", folder / "standalone"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((folder / "standalone.md").read_bytes(), (folder / "gap.md").read_bytes())

    def test_all_stages_use_verified_object_and_failed_retries_do_not_reuse_results(self):
        root = self.base / "mock"
        c = self.c
        for directory, suffix in [("S2_hip", ".hip"), ("S3_asm/kernels", ".s")]:
            (root / directory).mkdir(parents=True)
            (root / directory / (c["kernel_symbol"] + suffix)).write_text("mock")
        (root / "S3_asm/kernels" / (c["kernel_symbol"] + ".flat.s")).write_text("flat mock")
        v, b, t = samples(c)
        obj = root / "kernel.co"
        obj.write_bytes(b"synthetic")
        records = {"hip": dict(v, **v["launch"]), "verify": v, "bench": b, "ttrace": t}
        calls = []

        def execute(cmd, check):
            step = "hip" if "S2_hip/run.sh" in cmd[0] else cmd[1]
            flat = step == "verify" and "--code-object" in cmd
            calls.append("flat" if flat else step)
            if step in ("bench", "ttrace"):
                self.assertEqual(Path(cmd[cmd.index("--code-object") + 1]).read_bytes(), obj.read_bytes())
            data = records[step]
            data["code_object"] = str(obj)
            data["code_object_sha256"] = hashlib.sha256(obj.read_bytes()).hexdigest()
            Path(cmd[cmd.index("--json") + 1]).write_text(json.dumps(data))

        args = SimpleNamespace(plan=self.plan, stage="all", dry_run=False, rounds=3, cache_check=False)
        with (
            patch.object(validate, "ROOT", root),
            patch.object(bench,"prepare_code_object",return_value={
                "code_object": str(obj),"code_object_sha256":hashlib.sha256(obj.read_bytes()).hexdigest()
            }),
            patch.object(validate.subprocess, "run", side_effect=execute),
            patch("builtins.print"),
        ):
            self.assertEqual(validate.run_one(args, c, root)["symbol"], c["symbol"])
            self.assertEqual(calls, ["hip", "verify", "flat", "bench", "ttrace"])
            args.stage = "bench"
            (root / c["symbol"] / "verified.co").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "CO"):
                validate.run_one(args, c, root)
            args.stage = "report"
            with self.assertRaises(FileNotFoundError):
                validate.run_one(args, c, root)
        folder = root / c["symbol"]
        self.assertFalse((folder / "gap.md").exists())
        self.assertTrue(list(folder.glob("previous-*/bench.json")))

    def test_removed_interfaces_are_rejected(self):
        for option in [("--pipeline", "direct"), ("--scheduler", "templates"), ("--base-profile",)]:
            res = command(*self.search, *option, "--plan", self.base / "invalid.json")
            self.assertNotEqual(res.returncode, 0)
        self.assertFalse((self.base / "invalid.json").exists())

    def test_publication_rollback(self):
        a, b = self.base / "a", self.base / "b"
        a.write_text("keep")
        import os

        replace = os.replace

        def fail(src, dest):
            if dest == b:
                raise OSError("publish")
            return replace(src, dest)

        with patch("os.replace", side_effect=fail), self.assertRaises(OSError):
            publish_files({a: "changed", b: "failed"})
        self.assertEqual(a.read_text(), "keep")
        self.assertFalse(b.exists())
