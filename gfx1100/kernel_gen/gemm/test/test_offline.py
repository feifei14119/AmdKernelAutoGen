"""Exercise the actual CPU command in a checkout containing no old kernels."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GFX = ROOT.parents[1]
sys.path.insert(0, str(GFX))


class Sandbox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        cls.tree = cls.base / "repo/gfx1100"
        cls.cwd = cls.tree / "kernel_gen/gemm"
        for folder in (GFX / "gpu_sim", GFX / "asm_opt", GFX / "ttrace_tools", ROOT):
            for f in folder.rglob("*"):
                if not f.is_file() or f.is_relative_to(ROOT / "S6_bench"):
                    continue
                if set(f.relative_to(folder).parts) & {
                    "test",
                    "tests",
                    "out",
                    "result",
                    "report",
                    "reports",
                    "plans",
                    "selected",
                    "runs",
                    ".workflow",
                    "experiments",
                    "peekperf_regression",
                    "__pycache__",
                }:
                    continue
                if (
                    f.name != "run.sh"
                    and not (f.parent == ROOT / "knowledge" and f.suffix in {".json", ".md"})
                    and f.suffix not in {".py", ".inc", ".in", ".cpp"}
                    and not (
                        f.parent
                        in {
                            ROOT / "S1_design",
                            ROOT / "S1_design/scheduler",
                            ROOT / "S1_design/hw_profile",
                            ROOT / "S1_design/search_space",
                            GFX / "gpu_sim/profiles",
                        }
                        and f.suffix in {".html", ".js", ".json"}
                    )
                ):
                    continue
                dst = cls.tree / f.relative_to(GFX)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dst)
        # Applied to the workflow and the Design subprocess. Disallow driver,
        # network and external compiler use even on a ROCm development host.
        (cls.base / "sitecustomize.py").write_text("""
import sys
def guard(event,args):
    if event=="open" and str(args[0]).startswith(("/dev/kfd","/dev/dri","/opt/rocm")):
        raise RuntimeError("GPU access")
    if event.startswith("socket.") or event=="subprocess.Popen" and args[0]!=sys.executable:
        raise RuntimeError("unexpected external access")
sys.addaudithook(guard)
""")
        cls.out = cls.base / "cpu"


    @classmethod
    def invoke(cls, *args, rc=0):
        env = dict(
            PATH="",
            HOME=str(cls.base),
            PYTHONPATH=str(cls.base),
            ROCM_PATH="/unavailable",
            PYTHONNOUSERSITE="1",
        )
        proc = subprocess.run(
            [sys.executable, "-B", "workflow.py", "offline", *args],
            cwd=cls.cwd,
            env=env,
            text=True,
            capture_output=True,
            timeout=int(os.environ.get("GEMM_TEST_TIMEOUT", "180")),
        )
        if proc.returncode != rc:
            raise AssertionError((proc.returncode, proc.stdout, proc.stderr))
        return proc


class Gate(Sandbox):
    def test_explicit_representatives(self):
        folder = self.base / "classic"
        self.invoke("--out", folder, "--", "--mode", "peek-perf", "--representatives", "4", rc=2)
        plan = json.loads((folder / "design/plan.json").read_text())
        self.assertEqual(plan["validation"]["policy"], "nominal_representatives")
        self.assertEqual(len(plan["validation_order"]), 4)
        self.assertEqual({c["tile"]["lds_buffers"] for c in plan["candidates"]}, {1, 2, 3, 4})
        self.assertFalse((folder / "candidates").exists())

    def test_fresh_and_resume_require_gpu(self):
        hardware = self.cwd / "S5_isaOpt/out/hardware/keep.s"
        hardware.parent.mkdir(parents=True)
        hardware.write_text("hardware")
        offline = self.cwd / "S5_isaOpt/out/offline"
        old = offline / "history/old/kernel.s"
        old.parent.mkdir(parents=True)
        old.write_text("archived")
        self.assertIn("将归档", self.invoke("--dry-run").stdout)
        self.assertTrue(old.exists())
        self.assertIn("resume --gpu", self.invoke("fresh", rc=2).stdout)
        self.assertFalse(old.exists())
        archives = self.base / ".local/state/ff-rocm-play/gemm"
        self.assertEqual([x.read_text() for x in archives.glob("*/files/S5_isaOpt/out/offline/history/old/kernel.s")], ["archived"])
        checkpoint = offline / "history/.active.json"
        state = json.loads(checkpoint.read_text())
        self.assertFalse(state["done"])
        batch = offline / "history" / state["batch"]
        plan = json.loads((batch / "design/plan.json").read_text())
        self.assertEqual(plan["validation"]["policy"], "portfolio")
        self.assertTrue(plan["constraints"]["materialize_seeds"])
        self.assertTrue(plan["validation_order"])
        self.assertTrue(all("rings" in c["frozen_ir"] for c in plan["candidates"]))
        # Both origins must be scored. A tied-leader queue can contain just one origin.
        archive = plan["automatic"]["archive"]
        index = (batch / "design" / archive["index"]).read_bytes()
        self.assertEqual(hashlib.sha256(index).hexdigest(), archive["index_sha256"])
        origins = {r["id"]: bool(r.get("uniform_seed"))
                   for r in json.loads(index)["candidates"]}
        self.assertEqual(set(origins.values()), {True, False})
        for candidate in plan["candidates"]:
            self.assertEqual(bool(candidate["assessment"].get("uniform_seed")),
                             origins[candidate["symbol"]])
        self.assertEqual(state["cache"], "DRAM")
        self.assertEqual(plan["profile"]["cache_scenario"], "dram")
        self.invoke("resume", "--seed", "7", rc=1)
        self.invoke("resume", rc=2)
        self.assertFalse((batch / "candidates").exists())
        self.invoke("resume", "--gpu", rc=1)  # guarded sandbox has no ROCm
        self.assertFalse(list(batch.rglob("*.s")))
        self.assertFalse((batch / "manifest.json").exists())
        self.assertFalse((offline / "recommended.s").exists())
        self.assertEqual(hardware.read_text(), "hardware")
        self.assertTrue(checkpoint.exists())

    def test_legacy_manifest_rejected(self):
        path = self.base / "legacy"
        path.mkdir()
        for schema in ("gemm-offline/1", "gemm-offline/2"):
            (path / "manifest.json").write_text(json.dumps(dict(schema=schema, kind="offline_proposal")))
            self.assertIn("GPU-verified", self.invoke("--verify", path, rc=1).stderr)


class Offline(Sandbox):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.verified = Path(os.environ.get("GEMM_TEST_VERIFIED", ROOT / "S5_isaOpt/out/offline")).resolve()
        if not (cls.verified / "manifest.json").exists():
            raise unittest.SkipTest("set GEMM_TEST_VERIFIED to a real GPU-verified peek-perf package")
        cls.invoke("optimize", "--from-asm", cls.verified, "--out", cls.out, "--isa-limit", "2")
        cls.plan = cls.out / "design/plan.json"

    def test_reject_invalid_gpu_receipts_even_with_new_inventory(self):
        folder = self.base / "altered"
        shutil.copytree(self.out, folder)
        proof = next(folder.glob("candidates/*/verification"))
        manifest = folder / "manifest.json"
        original = json.loads(manifest.read_text())
        for stage in ("hip", "asm", "flat"):
            src = proof / (stage + ".json")
            extra = [(src, "dep_mode")] if stage != "hip" else []
            for file, field in (*extra, (src, "passed"), (src, "verified_outputs"), (src, "source_sha256"),
                                (src, "device"), (src, "plan_sha256"), (src.with_suffix(".co"), None)):
                saved = file.read_bytes()
                if field:
                    record = json.loads(saved)
                    if field in ("passed", "verified_outputs"):
                        record["verification"][field] = False if field == "passed" else 1
                    else:
                        record[field] = "wrong"
                    file.write_text(json.dumps(record))
                else:
                    file.write_bytes(saved + b"!")
                current = json.loads(json.dumps(original))
                current["files"][str(file.relative_to(folder))] = hashlib.sha256(file.read_bytes()).hexdigest()
                manifest.write_text(json.dumps(current))
                self.invoke("--verify", folder, rc=1)
                file.write_bytes(saved)
        manifest.write_text(json.dumps(original))
        self.invoke("--verify", folder)

    def test_proofs_and_simulation(self):
        s = json.loads((self.out / "summary.json").read_text())
        self.assertEqual(s["status"], "complete")
        self.assertFalse(s["gpu_verified"])
        self.assertEqual(s["baseline_validation"], "gfx1100-full")
        self.assertEqual(s["kernel_format"], "flat")
        for pick in s["recommendations"]:
            self.assertEqual((self.out / pick["file"]).read_bytes(),
                             (self.out / pick["source"]).read_bytes())
            self.assertNotIn(".macro", (self.out / pick["file"]).read_text())
        plan = json.loads(self.plan.read_text())
        self.assertEqual([x["symbol"] for x in s["candidates"]], plan["validation_order"])
        self.assertEqual(len(s["candidates"]), plan["validation"]["requested"])
        expected = {}
        for i, symbol in enumerate(plan["validation_order"]):
            suffix = ("." + symbol if i else "") + ".pipeline.json"
            expected[symbol] = json.loads(self.plan.with_suffix(suffix).read_text())
        if plan["constraints"].get("materialize_seeds"):
            self.assertEqual(plan["validation"]["policy"], "portfolio")
            for candidate in s["candidates"]:
                ir = expected[candidate["symbol"]]
                self.assertEqual(set(ir["staged"]), set(ir["rings"]))
                self.assertEqual(candidate["fragment_depths"], ir["fragment_depths"])
        elif plan["validation"]["policy"] == "portfolio":
            copies = 2 if plan["profile"].get("transfer_objective") else 1
            self.assertCountEqual(
                [(x["staged"], x["slots"]) for x in s["candidates"]],
                [("AB", 2), ("AB", 4)] + [("A", 2), ("B", 2), ("", 0), ("", 0), ("", 0)] * copies,
            )
            self.assertCountEqual(
                [sorted(set(x["fragment_depths"]["A"] + x["fragment_depths"]["B"]))
                 for x in s["candidates"] if not x["staged"]],
                [[2], [3], [1, 2]] * copies,
            )
        else:
            self.assertEqual(plan["validation"]["policy"], "nominal_representatives")
            self.assertEqual({x["slots"] for x in s["candidates"]}, {1, 2, 3, 4})
        # Product portfolios can include explicitly unranked, non-converged
        # paths. Reconcile every row and never let one become a recommendation.
        self.assertGreater(s["scored"], 0)
        scored = variants = 0
        self.assertEqual(
            (self.out / "recommended.s").read_bytes(),
            (self.out / "kernels/single-path/recommended.s").read_bytes(),
        )
        for x in s["candidates"]:
            folder = self.out / "candidates" / x["symbol"]
            self.assertTrue((folder / "hip" / (x["kernel_symbol"] + ".hip")).exists())
            static = json.loads((folder / "static.json").read_text())
            pipe = expected[x["symbol"]]
            self.assertEqual(x["slots"], pipe["lds_slots"])
            self.assertEqual(x["staged"], pipe["staged"])
            self.assertEqual(x["block_mnk"], pipe["block_mnk"])
            if x["staged"] != "AB":
                self.assertEqual(x["fragment_depths"], pipe["fragment_depths"])
                self.assertEqual(static["layout"]["fragment_depths"], x["fragment_depths"])
                self.assertEqual(static["layout"]["period"], static["period"])
                self.assertEqual(static["layout"]["outputs"], x["block_mnk"][0] * x["block_mnk"][1])
            self.assertGreater(static["residency"]["capacity"], 0)
            # The DAG bound accounts for recurrence and service. Design also
            # constrains service within the legal issue windows.
            macro = pipe["macro_bound"]
            floor = static["design_bound"]["steady_interval_bound"]
            # The plain DAG omits Design's 0 <= start <= II - span.
            # Replay those bounds as cycles through a shared origin.
            from gpu_sim.bounds import dag
            nodes = [dict(id="origin", after=[])]
            links = []
            scale = macro.get("repeats", 1)
            by_id = {}
            for w in macro["windows"]:
                key = str(w["id"])
                by_id[key] = dict(id=key, after=["origin"])
                end = "end" + key
                nodes.append(dict(id=end, after=[key], cycles=scale * w["span"]))
                links.append({"from": end, "to": "origin", "distance": 1})
            for i, edge in enumerate(macro["edges"]):
                key, target = f"lag{i}", str(edge["target"])
                nodes.append(dict(id=key, after=[str(edge["source"])], cycles=scale * edge["lag"]))
                if edge["distance"]:
                    links.append({"from": key, "to": target, "distance": edge["distance"]})
                else:
                    by_id[target]["after"].append(key)
            rec = dag(nodes + list(by_id.values()), recurrences=links)["recurrence_cycles"]
            self.assertAlmostEqual(rec, macro["recurrence"], places=6)
            self.assertAlmostEqual(floor, max(macro["resource"], static["design_bound"]["recurrence_cycles"]))
            combined = max(floor, rec)
            self.assertGreaterEqual(macro["window_gap"], 0)
            self.assertAlmostEqual(combined + macro["window_gap"], macro["cycles"], places=6)
            self.assertAlmostEqual(macro["cycles"] / x["tile_k"], static["design_sclk_per_k"])
            predictions = json.loads((folder / "predictions.json").read_text())
            rows = predictions["rows"]
            asm = [r for r in rows if r["stage"] == "asm"]
            self.assertEqual(len(asm), 1)
            self.assertEqual(predictions["isa_parents"], [asm[0]["id"]])
            self.assertNotIn("asm_selected", predictions)
            kernels = folder / "asm/kernels"
            name = x["kernel_symbol"]
            self.assertEqual({f.name for f in kernels.iterdir()}, {name+".s", name+".flat.s",name+".semantic.json"})
            self.assertIn(".macro step", (kernels / (name+".s")).read_text())
            self.assertNotIn(".macro", (kernels / (name+".flat.s")).read_text())
            final = self.out / x["exported"]["file"]
            self.assertNotIn(".macro", final.read_text())
            if x["exported"]["stage"] == "asm":
                self.assertEqual(final.read_bytes(), (kernels / (name+".flat.s")).read_bytes())
            children = [r for r in rows if r["stage"] == "isa_opt"]
            self.assertEqual(predictions["isa_limit_per_parent"], 2)
            self.assertEqual(len(children), 2)
            for child in children:
                self.assertEqual(child["parent"], asm[0]["id"])
                self.assertNotIn("clauses", child["proof"])
                self.assertGreater(child["proof"]["inversions"], 0)
                self.assertNotEqual(child["order"], asm[0]["order"])
                self.assertCountEqual(child["order"], asm[0]["order"])
            # Fragment rings permit proven non-memory moves across ordinary fences.
            if x["staged"] == "AB":
                self.assertTrue(any(r["proof"].get("crossings") for r in children))
            else:
                from asm_opt.frontend import parse
                from asm_opt.analysis import dependencies
                from asm_opt.micro.sync import prove_crossing

                program = parse((kernels / (name+".flat.s")).read_text())
                graph = dependencies(program)
                for child in children:
                    order = child["order"]
                    for event in child["proof"].get("crossings", []):
                        i, j = event["instruction"], event["fence"]
                        if program.code[i].memory:
                            self.assertEqual(program.code[j].op, "s_waitcnt")
                            self.assertNotIn(program.code[i].counter, graph["waits"][j]["limits"])
                        self.assertIn(program.code[j].op, ("s_waitcnt", "s_barrier"))
                        self.assertNotEqual(i < j, order.index(i) < order.index(j))
                        self.assertEqual(event, prove_crossing(program, graph, program.code[j], program.code[i]))
            self.assertEqual({r["stage"] for r in rows}, {"asm", "isa_opt"})
            self.assertEqual(len({r["id"] for r in rows}),len(rows))
            if x["staged"] == "AB" and x["slots"] in (2, 4):
                mixed = [r for r in rows if r["stage"]=="isa_opt" and any(r["interleaving"].values())]
                self.assertTrue(mixed)
                priority = json.loads((self.out / "handoff.json").read_text())["priority"]
                self.assertTrue(any(f"candidates/{x['symbol']}/{r['source']}" in priority for r in mixed))
            for row in rows:
                p = row["prediction"]
                variants += 1
                self.assertIn(
                    ".amdhsa_kernel " + x["kernel_symbol"], (folder / row["source"]).read_text()
                )
                if p["status"] == "unranked":
                    self.assertIn("rings", pipe)
                    self.assertEqual(p["reason"], "non-converged path")
                    self.assertNotIn("sclk_per_k", p)
                    self.assertFalse(any(pick.get("variant") == row["id"] for pick in s["recommendations"]))
                    if row["stage"] == "isa_opt":
                        self.assertNotEqual(row["id"], x["exported"]["variant"])
                    continue
                scored += 1
                self.assertIn("ordered_lds_dispatch",p["paths"][0]["scenarios"])
                dual_path = "rings" not in pipe and x["tile_k"] == 16
                self.assertEqual(len(p["paths"]), 2 if dual_path else 1)
                self.assertEqual(
                    p["sclk_per_k"], max(path["period"] for path in p["paths"]) / x["tile_k"]
                )
                self.assertTrue(all(path["converged"] for path in p["paths"]))
        self.assertEqual((scored, variants), (s["scored"], s["variants"]))
        if scored != variants:
            self.assertEqual(s["simulation_status"], "partial")
        self.invoke("--verify", self.out, "--replay")

    def test_move_and_tamper(self):
        new = self.base / "moved"
        shutil.copytree(self.out, new)
        self.invoke("--verify", new)
        (new / "recommended.s").write_text("changed")
        self.invoke("--verify", new, rc=1)
        self.invoke("--out", new, rc=1)
        self.assertEqual((new / "recommended.s").read_text(), "changed")

    def test_unavailable_profile(self):
        new = self.base / "missing"
        if not os.environ.get("GEMM_TEST_UNRANKED"):
            self.skipTest("set GEMM_TEST_UNRANKED to a GPU-verified package without a sim profile")
        self.invoke("optimize", "--from-asm", os.environ["GEMM_TEST_UNRANKED"],
                    "--out", new, "--isa-limit", "1")
        self.assertTrue((new / "fallback.s").exists())
        self.assertNotIn(".macro", (new / "fallback.s").read_text())
        self.assertTrue(all(p["source"].endswith(".flat.s")
                            for p in json.loads((new / "summary.json").read_text())["recommendations"]))
        self.assertFalse((new / "recommended.s").exists())
        self.assertEqual(json.loads((new / "summary.json").read_text())["scored"], 0)
        self.assertIn("gpu_sim_prob", (new / "probe_requests.json").read_text())

    def test_imported_design_evidence(self):
        src = self.base / "imported-evidence"
        shutil.copytree(self.plan.parent, src)
        for f in src.glob("*.html"):
            f.write_text("stale")
        for f in src.glob("*.md"):
            f.unlink()
        output = self.base / "imported-asm"
        self.invoke("--plan", src / "plan.json", "--until", "asm", "--out", output, rc=2)
        design = output / "design"
        for name in ("plan.json", "plan.search.jsonl.gz", "plan.candidates.json",
                     "plan.probe_requests.json"):
            self.assertEqual((design / name).read_bytes(), (src / name).read_bytes())
        for f in self.plan.parent.iterdir():
            self.assertTrue((design / f.name).is_file(), f.name)
            if f.suffix == ".html":
                self.assertNotEqual((design / f.name).read_text(), "stale")
        for name in ("plan.candidates.json", "plan.search.jsonl.gz", "plan.probe_requests.json"):
            path = src / name
            if name == "plan.probe_requests.json" and not json.loads(
                self.plan.read_text()
            )["automatic"].get("probe_requests_sha256"):
                # Legacy plans have no digest for this companion. Without the
                # candidate index the importer must omit the untrusted report.
                record = json.loads(path.read_text())
                record["query"]["dtype"] = "wrong"
                path.write_text(json.dumps(record))
                legacy = self.base / "legacy-untrusted"
                self.invoke("--plan", src / "plan.json", "--until", "asm", "--out", legacy, rc=2)
                self.assertFalse((legacy / "design" / name).exists())
                path.unlink()
                continue
            path.write_bytes(path.read_bytes() + b" ")
            failed = self.invoke("--plan", src / "plan.json", "--until", "asm",
                                 "--out", self.base / ("corrupt-" + name), rc=1)
            self.assertIn("digest mismatch", failed.stderr)
            path.unlink()
        minimal = self.base / "minimal"
        self.invoke("--plan", src / "plan.json", "--until", "asm", "--out", minimal, rc=2)
        self.assertIn("缺少可核验", (minimal / "design/plan.md").read_text())
        self.assertTrue((minimal / "design/plan.pipeline.html").exists())
        self.assertFalse((minimal / "design/plan.candidates.html").exists())

    def test_inputs(self):
        dest = self.base / "bad"
        self.invoke("--out", dest, "--", "--report=elsewhere", rc=1)
        self.invoke("--out", dest, "--isa-limit", "0", rc=1)
        self.invoke("--out", dest, "--plan", self.plan, "--", "--mode", "peek-perf", rc=1)
        self.assertFalse(dest.exists())

    def test_drift_and_missing_pipeline(self):
        d = self.base / "changed"
        d.mkdir()
        for src in self.plan.parent.glob("*.json"):
            shutil.copyfile(src, d / src.name)
        for path in d.glob("*.pipeline.json"):
            data = json.loads(path.read_text())
            data["lds_slots"] += 1
            path.write_text(json.dumps(data))
        bad = self.base / "refused"
        self.invoke("--out", bad, "--plan", d / self.plan.name, "--gpu", rc=1)
        self.assertFalse((bad / "manifest.json").exists())
        self.assertTrue(all(x["reason"] == "pipeline drift"
                            for x in json.loads((bad / "summary.json").read_text())["candidates"]))
        (d / "plan.pipeline.json").unlink()
        self.invoke("--out", self.base / "missing_pipe", "--plan", d / self.plan.name, rc=1)

    def test_incomplete_simulation_and_bad_abi(self):
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                """
import sys
sys.path[:0]=["../..","S1_design"]
from pathlib import Path
from unittest.mock import patch
from asm_opt.core import read
from S3_asm.generate import admit,render,layout
from S3_asm.predict import predict
plan=Path(sys.argv[1])
data=read(plan)
seen = set()
for symbol in data["validation_order"]:
    candidate = next(c for c in data["candidates"] if c["symbol"] == symbol)
    packed = candidate["frozen_ir"].get("pre_shuffle", "")
    if packed in seen:
        continue
    seen.add(packed)
    b=admit(plan,data,symbol)
    hip = render(b,"hip")
    cases = [("unsigned ldc)", "unsigned stride)")]
    if "rings" in b.pipe:
        for side, axis, extent in [("A","row","M"), ("B","col","N")]:
            if side in packed:
                cases.append((f"physical_k(t) * {extent} +", "physical_k(t) * TileK +"))
            else:
                stride = f"(block_{axis} + row) * ld{side.lower()}"
                cases.append((stride, stride[:-1]+("b" if side=="A" else "a")))
    else:
        cases.append(("size_t(row) * lda", "size_t(row) * ldb"))
    for old,new in cases:
        changed = hip.replace(old, new)
        assert changed != hip, "test failed to mutate HIP"
        try: layout(b,changed,render(b,"s"))
        except ValueError: pass
        else: raise AssertionError("invalid HIP")
with patch("S3_asm.predict.stream",return_value=[]), patch("S3_asm.predict.simulate",return_value={"converged":False}) as sim:
    row=predict({"wgp":48},None,[dict(name="low",period=2,waves=4)],32,48,"GL2")
    assert sim.call_count==2 and row["status"]=="unranked" and "sclk_per_k" not in row
""",
                self.plan,
            ],
            cwd=self.cwd,
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_stage_entry_points(self):
        def stage(level, *args, rc=0):
            proc = subprocess.run(
                ["bash", f"{level}/run.sh", *args],
                cwd=self.cwd,
                env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(self.base), "HOME": str(self.base)},
                capture_output=True,
                text=True,
                timeout=int(os.environ.get("GEMM_TEST_TIMEOUT", "180")),
            )
            self.assertEqual(proc.returncode, rc, proc.stdout + proc.stderr)
            if not rc:
                return Path(proc.stdout.splitlines()[0].removeprefix("Offline "))

        stage("S3_asm", self.plan, "--offline", rc=1)
        stage("S3_asm", self.plan, rc=2)
        stage("S3_asm", self.plan, "--gpu", "--offline", rc=1)
        if json.loads((self.verified / "summary.json").read_text())["until"] != "asm":
            self.skipTest("set GEMM_TEST_VERIFIED to a verified ASM stage package")
        first = self.base / "stage-asm"
        shutil.copytree(self.verified, first)
        self.assertFalse(list(first.glob("candidates/*/isa_opt")))
        self.assertFalse((first / "recommended.s").exists())
        self.assertFalse((first / "fallback.s").exists())
        symbols = {x["kernel_symbol"] for x in json.loads(self.plan.read_text())["candidates"]}
        self.assertEqual({x.name for x in (first / "kernels").glob("*.flat.s")},
                         {name + ".flat.s" for name in symbols})
        for folder in (first / "candidates").iterdir():
            data = json.loads((folder / "predictions.json").read_text())
            self.assertEqual(len(data["rows"]), 1)
            source = folder / data["rows"][0]["source"]
            self.assertEqual(source.read_bytes(), (first / "kernels" / source.name).read_bytes())
        self.invoke("--verify", first, "--replay")
        second = stage("S5_isaOpt", "--offline", first, "--isa-limit", "2")
        self.assertNotEqual(first, second)
        current = self.cwd/"S5_isaOpt/out/offline"
        self.invoke("--verify", current)
        self.invoke("--verify", first)
        self.assertEqual((current/"recommended.s").read_bytes(),(second/"recommended.s").read_bytes())
        self.assertEqual({x.name for x in (current / "kernels").glob("gemm_*.s")},
                         {name + ".s" for name in symbols})
        self.assertIn("稳态", (current/"summary.md").read_text())
        self.assertTrue((current.parent/"index.html").is_file())
        self.assertIn(second.name, (current/"history/index.html").read_text())
        for name in ("recommended.s", "alternatives.json"):
            self.assertEqual((second / name).read_bytes(), (self.out / name).read_bytes())
        stage("S5_isaOpt", second, "--offline", rc=1)
        (first / "recommended.s").write_text("tamper")
        stage("S5_isaOpt", first, "--offline", rc=1)

    def test_offline_lifecycle(self):
        offline = self.cwd / "S5_isaOpt/out/offline"
        self.invoke("optimize", "--from-asm", self.out, "--isa-limit", "3", "--seed", "123")
        self.invoke("--verify", offline, "--replay")
        frozen = json.loads((offline / "frozen.json").read_text())
        self.assertEqual(frozen["seed"], 123)
        self.assertEqual(frozen["isa_limit"], 3)
        # The first two slots remain unhinted. A third slot can carry a
        # separately certified clause experiment if there is a legal VMEM run.
        hinted = 0
        for path in (offline / "candidates").glob("*/predictions.json"):
            rows = json.loads(path.read_text())["rows"]
            self.assertLessEqual(len(rows), 4)
            for j, row in enumerate(rows):
                if "clauses" in row["proof"]:
                    self.assertEqual(j, 3)
                    control = next(r for r in rows[:j] if r["id"] == row["proof"]["control"])
                    self.assertEqual(control["order"], row["order"])
                    self.assertNotIn("clauses", control["proof"])
                    self.assertTrue(row["proof"]["clauses"])
                    self.assertIn("s_clause ", (path.parent / row["source"]).read_text())
                    hinted += 1
        self.assertGreater(hinted, 0)
        self.assertTrue(frozen["parent_manifest_sha256"])
        for source in self.out.glob("candidates/*/verification/*"):
            self.assertEqual(source.read_bytes(), (offline / source.relative_to(self.out)).read_bytes())
        self.assertIn("asm_opt 一致", self.invoke("status").stdout)
        tool = self.tree / "asm_opt/space.py"
        saved = tool.read_bytes()
        try:
            tool.write_bytes(saved + b"\n")
            self.assertIn("asm_opt 已变化", self.invoke("status").stdout)
            self.assertIn("asm_opt", (offline.parent / "offline-versions.js").read_text())
        finally:
            tool.write_bytes(saved)
        self.assertIn("asm_opt 一致", self.invoke("status").stdout)
        self.invoke("--verify", offline)
