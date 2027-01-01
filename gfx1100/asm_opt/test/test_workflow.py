import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from asm_opt.__main__ import main
from asm_opt.analysis import dependencies
from asm_opt.core import read, save, sha
from asm_opt.frontend import parse
from asm_opt.plugin import Generic
from asm_opt.reorder import verify, wait_candidates
from asm_opt.test.kernels.generate import generate


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        generate(self.root)
        self.src = self.root / "vector_add.s"
        self.run_dir = self.root / "run"

    def cli(self, *args):
        with patch("sys.argv", ["asm_opt", *map(str, args)]):
            return main()

    def tune(self, *options):
        return self.cli("tune", "--seed", self.src, "--out", self.run_dir, *options)

    def test_replay(self):
        t = self.tune("--budget", 2)
        for key in t["selected"]:
            d = self.root / key
            self.cli("replay", "--run", self.run_dir, "--variant", key, "--out", d)
            self.assertEqual(sha(d / "kernel.s"), key)
        self.assertRaises(FileExistsError, self.tune)

    def test_parent(self):
        key = self.tune("--level", "L1")["selected"][0]
        t = self.cli(
            "tune", "--parent-run", self.run_dir, "--parent-variant", key, "--out", self.root / "l2"
        )
        self.assertTrue(t["selected"])
        self.assertEqual(read(self.root / "l2/manifest.json")["parent"]["variant"], key)

    def test_invalid_plugin_context(self):
        with self.assertRaises(ValueError):
            self.tune("--candidate", "bogus")

    def test_tamper(self):
        key = self.tune()["selected"][0]
        self.src.write_text("s_endpgm")
        with self.assertRaisesRegex(ValueError, "input changed"):
            self.cli(
                "replay", "--run", self.run_dir, "--variant", key, "--out", self.root / "replay"
            )

    def test_changed_plan(self):
        self.tune()
        save(self.run_dir / "manifest.json", {"api": 1, "target": "gfx1100"})
        self.assertRaises(
            ValueError, self.cli, "report", "--run", self.run_dir, "--out", self.root / "html"
        )

    def test_immutable_search(self):
        key = self.tune()["selected"][0]
        save(self.run_dir / "search.json", {})
        with self.assertRaisesRegex(ValueError, "artifact changed"):
            self.cli(
                "replay", "--run", self.run_dir, "--variant", key, "--out", self.root / "replay"
            )

    def test_report(self):
        self.tune()
        dest = self.root / "html"
        r = self.cli("report", "--run", self.run_dir, "--out", dest)
        self.assertEqual(r["verified"], 0)
        self.assertGreater(r["pending"], 0)
        self.assertNotIn("__PAYLOAD__", (dest / "report.html").read_text())

    def test_advisor(self):
        path = self.root / "advisor.json"
        save(
            path,
            [
                {
                    "hypothesis": "independent",
                    "evidence": "no overlap",
                    "falsify": "test",
                    "actions": [{"op": "swap", "source": 8, "target": 9}],
                }
            ],
        )
        self.tune("--advisor", path)
        s = read(self.run_dir / "search.json")
        self.assertTrue(any("advisor" in v["families"] for v in s["archive"].values()))

    def test_wait_proof(self):
        source = "global_load_b32 v1,v0,s[0:1]\ns_waitcnt vmcnt(0)\nv_mov_b32 v4,7\ns_waitcnt vmcnt(0)\nv_mov_b32 v5,v1"
        p = parse(source)
        self.assertEqual(list(wait_candidates(p)), [(1, 3)])
        args = (
            p,
            dependencies(p),
            list(range(5)),
            Generic().groups(p),
            "L2",
            {1: "s_waitcnt vmcnt(1)"},
        )
        self.assertRaises(ValueError, verify, *args)
        self.assertTrue(verify(*args, True))
        for bad in [
            "s_barrier",
            "v_mov_b32 v2,v1",
            "v_mov_b32 v1,v4",
            "s_branch .L",
            "ds_load_b32 v2,v4",
        ]:
            self.assertFalse(list(wait_candidates(parse(source.replace("v_mov_b32 v4,7", bad)))))

    def test_region(self):
        self.tune("--region", 7)
        rows = read(self.run_dir / "search.json")["archive"]
        self.assertTrue(rows)
        for row in rows.values():
            self.assertTrue(all(i == j or 7 <= i <= 11 for i, j in enumerate(row["order"])))

    def test_reject_missing_build(self):
        self.tune()
        with self.assertRaises(FileNotFoundError):
            self.cli(
                "confirm",
                "--run",
                self.run_dir,
                "--variant",
                "baseline",
                "--reference",
                "missing",
                "--attempt",
                "missing",
                "--elements",
                1,
                "--policy",
                Path(__file__).with_name("policy.json"),
            )
