"""Lifecycle tests use temporary layouts, never the working set of a running job."""

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from asm_opt.core import save, sha, snapshot

from workflow import clean
from peekperf_regression import deliver
from workflow import handoff
from S3_asm import validate
from workflow import manual as workflow


class LegacyPublication(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.base = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = self.base / "repo/gfx1100/kernel_gen/gemm"
        self.root.mkdir(parents=True)
        for module in [clean, workflow, handoff, validate]:
            self.stack.enter_context(patch.object(module, "ROOT", self.root))
        self.stack.enter_context(
            patch.object(workflow, "STATE", self.root / ".workflow/active.json")
        )
        self.stack.enter_context(patch.object(clean, "ARCHIVES", self.base / "archive"))
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def file(self, name, text="sample"):
        f = self.root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)
        return f

    def test_production_republish_preserves_simulation(self):
        dest = self.root / "S5_isaOpt/out/hardware"
        self.file("S5_isaOpt/out/hardware/old.s")
        self.file("S5_isaOpt/out/hardware/manifest.json")
        before = snapshot(dest)
        evidence = self.file("S5_isaOpt/out/isa_opt/index.html")
        proposal = self.file("S5_isaOpt/out/offline/sample/recommended.s")
        self.assertEqual(before, clean.formal_snapshot(dest))

        def generate(plan, second, out):
            (out / "manifest.json").write_text("production")
            (out / "new.s").write_text("kernel")

        with (
            patch.object(deliver, "ROOT", self.root),
            patch.object(deliver, "generate", generate),
            patch.object(deliver, "verify"),
        ):
            deliver.publish(None, None)
            self.assertFalse((dest / "old.s").exists())
            self.assertTrue((dest / "new.s").is_file())
            self.assertEqual(proposal.read_text(), "sample")
            marker = (dest / "manifest.json").stat().st_ino
            deliver.publish(None, None)
            self.assertEqual((dest / "manifest.json").stat().st_ino, marker)
        self.assertEqual(len(list((dest / "history").glob("run-*/old.s"))), 1)
        self.assertIn('href="isa_opt/index.html"', (dest.parent / "index.html").read_text())
        self.assertEqual(evidence.read_text(), "sample")
        self.assertEqual(proposal.read_text(), "sample")


class Delivery(unittest.TestCase):
    @unittest.skipUnless(
        (clean.ROOT / "S5_isaOpt/out/hardware/manifest.json").is_file(), "no exported package"
    )
    def test_packaged_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = shutil.copytree(clean.ROOT / "S5_isaOpt/out/hardware", Path(tmp) / "hardware")
            with patch.object(clean, "ROOT", Path(tmp)):
                (dest / "history/example").mkdir(parents=True, exist_ok=True)
                (dest / "history/example/summary.json").write_text("{}")
                m = deliver.verify(dest)
                if m.get("schema") == "core-winner/1":
                    self.assertEqual(list(dest.glob("*.s")), [dest / "recommended.s"])
                    self.assertFalse((dest / "kernels").exists())
                    (dest / "recommended.s").write_text("drift")
                    with self.assertRaisesRegex(ValueError, "delivery"):
                        deliver.verify(dest)
                    return
                if m.get("schema") == "core-online/1":
                    self.assertEqual(deliver.read(dest / "manifest.json")["version"], 3)
                    row = max(m["kernels"], key=lambda x: x["rate"])
                    path = dest / "kernels" / (row["symbol"] + ".s")
                    self.assertEqual(path.read_bytes(), (dest / "recommended.s").read_bytes())
                    self.assertNotIn(".macro", path.read_text())
                    path.write_text("drift")
                    with self.assertRaisesRegex(ValueError, "delivery"):
                        deliver.verify(dest)
                    return
                if m["version"] == 2:
                    self.assertEqual(m["kernel_format"], "flat")
                    for entry in m["kernels"]:
                        source = (dest / entry["source"]).read_text()
                        self.assertNotIn(".macro", source)
                        self.assertEqual(source, deliver.flat_isa(source))
                row = m["kernels"][0]
                (dest / row["source"]).write_text("drift")
                with self.assertRaisesRegex(ValueError, "delivery"):
                    deliver.verify(dest)
