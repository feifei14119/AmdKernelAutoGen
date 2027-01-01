from pathlib import Path
import subprocess
import unittest
import tempfile

from harness.adapters import gfx1100 as adapter


class AdapterTests(unittest.TestCase):
    def test_impact(self):
        gates = adapter.commands(Path.cwd(), Path("/tmp/out with space"))
        self.assertEqual(set(gates) - {"model_cpu"}, set(adapter.impact(["gfx1100/asm_opt/core.py"])))
        self.assertEqual(set(gates) - {"model_cpu"}, set(adapter.impact(["unknown"])))
        self.assertIn("peek", adapter.impact(["gfx1100/kernel_gen/gemm/workflow.py"]))
        self.assertIn("model_cpu", adapter.impact(["gfx1100/model/engine/infer.py"]))
        for gate, cmd in gates.items():
            if "-c" in cmd or "-ec" in cmd:
                subprocess.run(["bash", "-n", "-c", cmd[cmd.index("-c" if "-c" in cmd else "-ec") + 1]],
                               check=True)
            with self.assertRaises(ValueError):
                adapter.validate_output(gate, Path("/nonexistent"))

    def test_conflicting_clock_environment(self):
        # Exercise just the guard with no production commands or device access.
        for gate in adapter.GPU_GATES:
            cmd = adapter.commands(Path.cwd(), Path.cwd())[gate]
            body = cmd[cmd.index("-c") + 1]
            guard = body[body.index("if [["):body.index("export GFX1100_CLOCK_POLICY")]
            for env in ({"GFX1100_CLOCK_POLICY":"manual"}, {"GFX1100_STANDARD_MHZ":"1"}):
                self.assertEqual(subprocess.run(["bash", "-c", guard], env=env).returncode, 2)

    def test_protocol(self):
        row = dict(protocol="gfx1100-auto-short", clock_policy="AUTO",
                   delay_before_input_ms=5, delay_between_dispatches=0, verified_inputs=True,
                   workpoint="device", workload="case", ring_size=17, actual_warmup=136)
        adapter.validate_measurement(row)
        for k in row:
            with self.assertRaises(ValueError):
                adapter.validate_measurement({x: v for x, v in row.items() if x != k})
        for k, v in (("actual_warmup", 153), ("ring_size", True), ("clock_policy", "locked"),
                     ("verified_inputs", 1), ("delay_between_dispatches", False)):
            with self.assertRaises(ValueError):
                adapter.validate_measurement({**row, k: v})

    def test_crossover(self):
        aa = [100, 102]
        slow = [100, 104]
        fast = slow[::-1]
        self.assertEqual(adapter.compare(aa, slow, fast), "regressed")
        self.assertEqual(adapter.compare(aa, fast, slow), "improved")
        self.assertEqual(adapter.compare(aa, slow, slow), "unresolved")
        self.assertEqual(adapter.compare(aa, slow, aa), "unresolved")
        with self.assertRaises(ValueError):
            adapter.compare(aa, slow, [1, float("nan")])

    def test_zero_exit_without_real_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scripts = root / "gfx1100/test"
            scripts.mkdir(parents=True)
            for name in ("check_workflow.sh", "check_generalization.sh"):
                (scripts / name).write_text("exit 0\n")
            for gate in ("public", "workflow"):
                subprocess.run(adapter.commands(root, root)[gate], check=True)
                with self.assertRaises(ValueError):
                    adapter.validate_output(gate, root)

    def test_pytest_must_match_junit(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for gate in ("workflow", "mlop_cpu"):
                log = out / f"{gate}.log"
                xml = out / f"{gate}.xml"
                prefix = "Design ['peek-perf']\nISA config config.json\n"
                log.write_text(prefix + "1 passed in 0.01s\n")
                with self.assertRaises(ValueError):
                    adapter.validate_output(gate, out)
                xml.write_text('<testsuites><testsuite tests="1" errors="0" skipped="0" failures="0">'
                               '<testcase name="test_one" classname="suite" /></testsuite></testsuites>')
                adapter.validate_output(gate, out)
                for bad in ("", "0 passed", "2 passed", "1 passed, 1 skipped", "1 failed, 1 passed"):
                    log.write_text(prefix + bad + " in 0.01s\n")
                    with self.assertRaises(ValueError):
                        adapter.validate_output(gate, out)

    def test_incomplete_cpu_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            report = out / "public-report"
            report.mkdir()
            (report / "commit").write_text("a" * 40)
            summary = "1 passed in 0.01s\n"
            (out / "public.log").write_text(summary * 3)
            for log in ("wmma-tests.log", "tests.log"):
                (report / log).write_text(summary)
            for name in ("schedules", "generic", "issue-ranking"):
                (report / f"{name}.json").write_text("{}")
            (out / "issue-ranking.json").write_text("{}")
            (out / "model.log").write_text("PASS prefill=128 decode=1 KV=129 \n")
            for gate in ("public", "simulator", "model_cpu"):
                with self.assertRaises(ValueError):
                    adapter.validate_output(gate, out)
