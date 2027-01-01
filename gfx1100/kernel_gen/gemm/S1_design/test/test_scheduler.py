"""CPU-only regression, mutation and artifact tests for the automatic scheduler."""

import json
import random
import subprocess
import sys
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from gemm_model import evaluate_pipeline
from gemm_pipeline import (
    analyze_resources,
    build_pipeline,
    lower_pipeline,
    schedule_digest,
    semantic_digest,
)
from gemm_types import Problem, Tile
from hardware import PROFILE_PATH, load_profile
from scheduler.constraints import Period, capacity
from scheduler.graph import Graph, Structure
from scheduler.scenarios import pareto, profiles
from scheduler.search import explore
from scheduler.space import Budget
from scheduler.verifier import verify

HERE = Path(__file__).resolve().parents[1]
REFERENCE = (
    "--mode peek-perf --mnk 576 768 640 --waves-m 2 --waves-n 2 --tile-k 32 "
    "--tiles-per-round 1 --lds-buffers 2 --vgpr-buffers 2 --prefetch-tiles 2 --copy-slots 2"
).split()


class GraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hw = load_profile(PROFILE_PATH)
        cls.p = Problem(576, 768, 640, "fp16", "rcr", (0, 0, 0))
        cls.t = Tile(2, 2, 3, 3, 32, True, 0, False, 2, 2, 2, 1, 2, "auto")
        cls.graph = Graph(cls.p, cls.t, Structure("AB", 2, 1))

    def program(self, order=None):
        ir = lower_pipeline(self.p, self.t, 2, graph=self.graph, order=order or self.graph.reference())
        analyze_resources(ir, self.hw)
        verify(ir)
        return ir

    def test_macro_order_invariance(self):
        a = self.graph.reference()
        b = tuple({"LA": "LB", "LB": "LA"}.get(x, x) for x in a)
        x, y = self.program(a), self.program(b)
        self.assertNotEqual(schedule_digest(x), schedule_digest(y))
        self.assertEqual(semantic_digest(x), semantic_digest(y))
        self.assertEqual(len([k for k in a if k.startswith("C")]), 2)
        one, two = [evaluate_pipeline(ir, self.hw) for ir in (x, y)]
        self.assertEqual(one["coreloop"]["bound"], two["coreloop"]["bound"])
        self.assertEqual(one["launch"], two["launch"])
        self.assertEqual((one["vgpr_est"], one["lds_bytes"]), (248, 24576))
        b = one["coreloop"]["bound"]
        self.assertEqual(b["cycles"], 612)
        self.assertEqual(b["resource"], b["services"]["计算"])
        self.assertGreater(b["vmem_margin"], 0)

    def test_single_slot_release_and_read_ahead(self):
        t = replace(self.t, lds_buffers=1)
        g = Graph(self.p, t, Structure("AB", 2, 1))
        order = g.reference()
        self.assertTrue(g.legal(order))
        self.assertLess(order.index("F"), order.index("WA"))
        self.assertLess(order.index("P"), order.index("R2"))
        self.assertLess(order.index("R2"), order.index("C1"))
        previous = "O0 R1 LA LB C0 O1 F C1 WA WB P R2".split()
        self.assertTrue(g.legal(previous))
        def evaluate(seq):
            ir = lower_pipeline(self.p, t, 2, graph=g, order=seq)
            analyze_resources(ir, self.hw)
            verify(ir)
            m = evaluate_pipeline(ir, self.hw)
            return semantic_digest(ir), m["launch"]["model_us"], m["coreloop"]["cycles"]

        self.assertEqual(evaluate(previous), evaluate(order))
        # Without prefetch C1 is a required predecessor of release.
        direct = Graph(self.p, replace(t, prefetch=0), Structure("AB", 1, 1))
        self.assertTrue(direct.legal(direct.reference()))
        self.assertLess(direct.reference().index("C1"), direct.reference().index("F"))

    def test_abc_and_shared_issue(self):
        # A ends at the join. B must finish before C.
        g = Period([500, 200, 400], [(1, 2, 200, 0)], {})
        rec, ii, early, late = g.solve(0)
        self.assertAlmostEqual(ii, 600)
        self.assertAlmostEqual(late[0] - early[0], 100)
        self.assertEqual(g.solve(650)[1], 650)
        g = Period([500, 200, 400], [(1, 2, 200, 0), (1, 0, 200, 0)], {})
        self.assertAlmostEqual(g.solve(0)[1], 700)
        # Two 50-cycle jobs share only the last 50 cycles of a 100-cycle period.
        g = Period([50, 50, 50], [(0, 1, 50, 0), (0, 2, 50, 0)], {"port": [(1, 50), (2, 50)]})
        self.assertAlmostEqual(g.solve(100)[1], 150)
        self.assertFalse(capacity([(0, 20, 12), (0, 20, 12)]))
        self.assertTrue(capacity([(0, 30, 15), (5, 12, 6)]))
        for d in (1, 2, 3):
            self.assertAlmostEqual(Period([1], [(0, 0, 1000, d)], {}).solve(0)[0], 1000 / d)
        with self.assertRaises(ValueError):
            Period([1], [(0, 0, 1, 0)], {})

    def test_long_latency_and_lifetimes(self):
        hw = dict(self.hw, chase_cycles=dict(self.hw["chase_cycles"], DRAM=2000))
        m = evaluate_pipeline(self.program(), hw)
        b = m["coreloop"]["bound"]
        self.assertGreater(b["recurrence"], b["resource"])
        self.assertGreater(b["critical_path"]["deficit_at_resource"], 0)
        self.assertAlmostEqual(
            b["critical_path"]["latency"] / b["critical_path"]["distance"], b["recurrence"], places=5
        )
        self.assertTrue(any(e["distance"] and e["target"][0].startswith("copy_free") for e in b["edges"]))
        self.assertTrue(
            any(e["source"][0] == "acc" and e["target"][0].startswith("read") for e in b["edges"])
        )
        self.assertTrue(
            any(e["source"][0].startswith("read") and e["target"][0] == "published_wait" for e in b["edges"])
        )
        self.assertTrue(all(w["slack"] >= 0 for w in b["windows"]))

    def test_batch_invariance_and_finite_tail(self):
        for k in (1, 33, 65, 8192):
            p = replace(self.p, k=k)
            scores = []
            for n in (1, 2, 3):
                t = replace(self.t, panels_per_batch=n, stagger=0)
                g = Graph(p, t, self.graph.spec)
                ir = lower_pipeline(p, t, 2, graph=g, order=g.reference())
                analyze_resources(ir, self.hw)
                m = evaluate_pipeline(ir, self.hw)
                launch = m["launch"]
                self.assertEqual(launch["global_load_steps"], 2 * ((k + 31) // 32))
                if k == 8192:
                    self.assertGreater(launch["skipped_rounds"], 0)
                scores.append((launch["tg_cycles"], m["coreloop"]["cycles"] / n))
            self.assertEqual(len(set(scores)), 1)

    def test_mutations_are_detected_without_the_generator(self):
        ir = self.program()
        for op in ("wait_vmem", "barrier", "ds_read", "wmma", "global_load", "ds_write"):
            with self.subTest(op=op), self.assertRaises(ValueError):
                damaged = deepcopy(ir)
                core = damaged["phases"]["coreloop"]
                step = next(x for x in core if x["op"] == op)
                core.remove(step)
                verify(damaged)
        for op, field, bad in [
            ("ds_read", "dst", ["Vfrag_B[0]"]),
            ("wmma", "acc_range", [0, 0]),
            ("global_load", "dst", ["Vcopy_A[1]"]),
            ("wait_vmem", "after", []),
        ]:
            with self.subTest(op=op), self.assertRaises(ValueError):
                damaged = deepcopy(ir)
                next(x for x in damaged["phases"]["coreloop"] if x["op"] == op)[field] = bad
                verify(damaged)
        early = deepcopy(ir)
        early["phases"]["epilogue"][0]["after"].pop()
        with self.assertRaisesRegex(ValueError, "写回"):
            verify(early)
        dup = deepcopy(ir)
        core = dup["phases"]["coreloop"]
        core.insert(0, core[0])
        with self.assertRaisesRegex(ValueError, "重复"):
            verify(dup)

    def test_random_periodic_programs(self):
        rng = random.Random(20261216)
        for _ in range(90):
            dtype = rng.choice(("fp16", "int8", "bf16", "fp32"))
            bk = 32 if dtype != "fp32" else 4
            staged = rng.choice(("AB", "A", "B", ""))
            slots = rng.choice((1, 2, 3)) if staged else 0
            depth = rng.choice((1, 2, 3)) if staged else 0
            w = min(depth, max(1, slots - 1))
            copies = max(1, depth - w + rng.randrange(2)) if staged else 0
            sets = rng.choice((1, 2))
            batch = rng.choice((1, 2, 3))
            p = Problem(65, 97, rng.choice((1, bk - 1, bk, 3 * bk + 1, 37 * bk - 1)), dtype, "crc", (3, 0, 5))
            t = Tile(
                1, rng.choice((1, 4)), 1, 1, bk, bool(staged), 0, False, depth, 0, slots, batch, sets, "auto"
            )
            spec = Structure(staged, copies, w, rng.randint(1, sets))
            graph = Graph(p, t, spec)
            order = graph.reference()
            ir = lower_pipeline(p, t, sets, graph=graph, order=order)
            analyze_resources(ir, self.hw)
            verify(ir)
            m = evaluate_pipeline(ir, self.hw)
            elem = {"int8": 1, "fp16": 2, "bf16": 2, "fp32": 4}[dtype]
            self.assertEqual(
                m["lds_bytes"],
                sum(x for x, y in zip(ir["block_mnk"], "AB") if y in staged) * slots * bk * elem,
            )
            self.assertGreater(m["model_us"], 0)
            self.assertLessEqual(m["coreloop"]["bound"]["efficiency"], 1.000001)
            launch = m["launch"]
            self.assertEqual(
                launch["global_load_steps"], ir["tiles"] * (len(staged) + (2 - len(staged)) * graph.slices)
            )
            self.assertGreaterEqual(launch["tg_cycles"], launch["chain_cycles"])

    def test_advisor_cannot_bypass_edges(self):
        class Dummy:
            def propose(self, spec, alternatives):
                yield Structure("AB", 0, 99)

        seen = []

        def evaluate(item, turn, parent):
            seen.append(item[3])
            return dict(id="x", bound=dict(vmem_margin=0), objective="kernel", rates=dict(nominal=1))

        choices = [("t", self.p, self.t, Structure("AB", j, 1), False) for j in (1, 2)]
        explore(choices, Budget(structures=1), evaluate, Dummy())
        self.assertEqual(seen, [item[3] for item in choices])
        with self.assertRaises(ValueError):
            self.graph.program(("P",))

    def test_no_implicit_capture_even_with_base_profile(self):
        with patch("hardware.ensure_capture", side_effect=AssertionError):
            load_profile(None)
            with (
                patch("hardware.PROFILE_PATH", Path("/missing/profile.json")),
                self.assertRaises(FileNotFoundError),
            ):
                load_profile(None)

    def test_scenario_overrides_and_ties(self):
        h = dict(self.hw, cache_scenario="dram")
        custom = dict(
            cache="gl2", latency=1.5, barrier_cycles=1.2, lds_completion_cycles=0.8, dram_read_GBs=0.9
        )
        varied = dict(profiles(h, {"stress": custom}))["stress"]
        self.assertEqual(varied["chase_cycles"]["GL2"], 1.5 * h["chase_cycles"]["GL2"])
        self.assertEqual(varied["barrier_cycles"]["4"], 1.2 * h["barrier_cycles"]["4"])
        self.assertEqual(h, self.hw | {"cache_scenario": "dram"})
        for bad in ({"x": {"latency": 0}}, {"nominal": {}}, {"x": {"unknown": 2}}):
            with self.assertRaises(ValueError):
                list(profiles(h, bad))
        self.assertCountEqual(
            list(pareto([(1, 2), (2, 1), (1, 2), (2, 3)], lambda x: x)), [(1, 2), (1, 2), (2, 1)]
        )


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.plan = self.root / "trial.json"

    def run_cli(self, *args, success=True):
        result = subprocess.run(
            [sys.executable, "-B", HERE / "gemm_design.py", *args],
            cwd=self.root,
            env={"PATH": "/nonexistent", "PYTHONHASHSEED": "13"},
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result

    def test_exact_subspace_and_non_selected_extraction(self):
        self.run_cli(
            *REFERENCE,
            "--sweep",
            "--plan",
            self.plan,
            "--candidates",
            "1",
            "--report",
            self.root / "result.md",
        )
        index = json.loads(self.plan.with_suffix(".candidates.json").read_text())["candidates"]
        self.assertEqual(len(index), 6)
        self.assertEqual(len({r["semantic_sha256"] for r in index}), 6)
        self.assertTrue(all("cuts" not in r for r in index))
        self.assertEqual(index[0]["bound"]["cycles"], 612)
        self.assertTrue((self.root / "result.candidates.html").is_file())
        self.assertTrue(json.loads((self.root / "result.missing_probes.json").read_text()))
        out = self.root / "extract.json"
        self.run_cli("extract", self.plan, index[-1]["id"], out)
        plan = json.loads(out.read_text())
        with patch("gemm_pipeline.lower_pipeline", side_effect=AssertionError):
            self.assertEqual(schedule_digest(build_pipeline(plan, "replay")), index[-1]["schedule_sha256"])
        for key, value in (("semantic_sha256", "bad"), ("score_Tops", -1)):
            damaged = deepcopy(plan)
            damaged["candidates"][0][key] = value
            with self.assertRaises(ValueError):
                build_pipeline(damaged, "broken")
        plan["candidates"][0]["frozen_ir"]["phases"]["coreloop"].pop()
        with self.assertRaisesRegex(ValueError, "摘要"):
            build_pipeline(plan, "broken")
        self.plan.with_suffix(".search.jsonl.gz").write_bytes(b"broken")
        self.run_cli("extract", self.plan, index[0]["id"], self.root / "bad.json", success=False)
        self.assertFalse((self.root / "bad.json").exists())

    def test_feedback_and_determinism(self):
        cmd = [
            *REFERENCE,
            "--path-a",
            "lds",
            "--path-b",
            "lds",
            "--structures",
            "1",
            "--plan",
            self.plan,
            "--report",
            self.root / "out.md",
            "--evaluations",
            "40",
        ]
        self.run_cli(*cmd)
        data = self.plan.read_bytes()
        plan = json.loads(data)
        self.assertEqual(plan["objective"], "steady")
        self.run_cli(*cmd, "--objective", "kernel", success=False)
        stats = plan["automatic"]
        self.assertLessEqual(stats["coverage"]["attempts"], 40)
        self.assertGreater(stats["structures"][-1]["iteration"], 0)
        self.assertEqual(stats["structures"][1]["parent"], stats["structures"][0]["id"])
        self.run_cli(*cmd, "--log")
        self.assertEqual(self.plan.read_bytes(), data)

    def test_fixed_cli_objectives_without_product(self):
        args = ["--mnk", "192", "128", "100", "--layout", "rcr", "--plan", self.plan,
                "--evaluations", "16"]
        for objective, extra in (("steady", []), ("kernel", ["--objective", "kernel"])):
            self.run_cli(*args, *extra)
            plan = json.loads(self.plan.read_text())
            self.assertEqual(plan["objective"], objective)
            candidates = plan["candidates"]
            self.assertTrue(candidates)
            for row in candidates:
                model = row["model"]
                self.assertEqual(row["score_Tops"], model["coreloop"]["rate_Tops"]
                                 if objective == "steady" else model["model_Tops"])
            scores = [r["score_Tops"] for r in candidates]
            self.assertEqual(scores, sorted(scores, reverse=True))
            build_pipeline(plan, "replay")

    def test_custom_structure_and_stress_profile(self):
        rule = dict(
            mode="fixed",
            wave_grid=[[2, 2]],
            wave_repeat=[[2, 2]],
            bk=[32],
            paths=["B"],
            lds_buffers=[2],
            copy_slots=[2],
            vgpr_buffers=[2],
            read_lead=[1],
            prefetch_tiles=[2],
            tiles_per_round=[1],
        )
        rules, profile = self.root / "rules.json", self.root / "profile.json"
        rules.write_text(json.dumps({"mixed": rule}))
        snap = json.loads(PROFILE_PATH.read_text())
        snap["sensitivity_scenarios"] = {"slow": {"barrier_cycles": 2}}
        profile.write_text(json.dumps(snap))
        self.run_cli(
            "--mnk",
            "192",
            "128",
            "100",
            "--strategies",
            rules,
            "--profile",
            profile,
            "--plan",
            self.plan,
            "--evaluations",
            "16",
        )
        plan = json.loads(self.plan.read_text())
        self.assertEqual(plan["automatic"]["scenario_source"], "profile.sensitivity_scenarios")
        r = plan["candidates"][0]
        self.assertEqual(r["implementation"]["lds_offsets_B"], {"B": 0})
        self.assertEqual(r["model"]["lds_bytes"], 8192)
        self.assertEqual(set(r["assessment"]["rates"]), {"nominal", "slow"})
        self.assertEqual(build_pipeline(plan, "test")["staged"], "B")

    def test_invalid_input_protection(self):
        self.run_cli(*REFERENCE, "--plan", self.plan, "--profile", self.root / "missing.json", success=False)
        self.assertFalse(self.plan.exists())
        self.run_cli(
            *REFERENCE, "--plan", self.plan, "--path-a", "direct", "--evaluations", "0", success=False
        )
        self.assertFalse(self.plan.exists())


if __name__ == "__main__":
    unittest.main()
