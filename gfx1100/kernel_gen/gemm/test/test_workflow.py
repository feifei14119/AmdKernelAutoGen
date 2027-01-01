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

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from asm_opt.core import save, sha, snapshot

from workflow import clean
from workflow import handoff
from S3_asm import validate
from workflow import manual as workflow


class Lifecycle(unittest.TestCase):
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

    def test_default_and_preview(self):
        self.file("S2_hip/gemm_old.hip")
        self.file("S3_asm/gemm_old.s")
        with patch.object(sys, "argv", ["workflow.py", "--dry-run"]):
            before = snapshot(self.root)
            workflow.main()
            self.assertEqual(before, snapshot(self.root))
        with (
            patch.object(sys, "argv", ["workflow.py"]),
            patch.object(workflow, "begin", return_value={}) as init,
            patch.object(workflow, "advance", return_value=0),
        ):
            workflow.main()
            args, opts = init.call_args.args
            self.assertEqual((args.mode, args.until), ("fresh", "result"))
            self.assertEqual(opts, ["--mode","peek-perf","--portfolio","--synthesize","--materialize-seeds"])

    def test_generation_cannot_finish_without_verification(self):
        with patch.object(sys, "argv", ["workflow.py", "--until", "generate"]), \
             contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            workflow.main()
        state = dict(plan="plan.json", done=dict(design="", hip="", hip_impl=""))
        with patch.object(workflow, "save_state"), patch.object(workflow, "generate") as generate:
            args = type("Args", (), dict(until="verify", gpu=False))
            self.assertEqual(workflow.advance(state, args), 2)
            generate.assert_not_called()

    def test_archive_scope(self):
        keep = [
            "S2_hip/verify.cpp",
            "S3_asm/bench.py",
            "S1_design/hw_profile/gpu.json",
            "S1_design/search_space/default.json",
            "S5_isaOpt/config/default.json",
            "S3_asm/lower.py",
            "asm_opt_plugin/l2/plugin.py",
            "S3_asm/handwritten.s",
            "S5_isaOpt/out/index.html",
            "S5_isaOpt/out/isa_opt/index.html",
            "S5_isaOpt/out/isa_opt/fidelity/kernels/candidate.flat.s",
            "S5_isaOpt/out/offline/history/.active.json",
            "S5_isaOpt/out/offline/__pycache__/x",
            "S5_isaOpt/out/offline/recommended.s",
        ]
        move = [
            "S1_design/plans/project/x.json",
            "S2_hip/report/old.md",
            "S3_asm/gemm_old.s",
            "S2_hip/gemm_old.hip",
            "S5_isaOpt/runs/old/variant",
            "S3_asm/kernels/gemm_x.flat.s",
            "S5_isaOpt/selected/versions/x/plan/y",
            "S5_isaOpt/out/hardware/index.html",
            ".workflow/active.json",
            "S3_asm/.build/temp",
            "S3_asm/__pycache__/x",
        ]
        for f in keep + move:
            self.file(f)
        dest = clean.archive(clean.targets())
        self.assertTrue((dest / "complete").exists())
        self.assertFalse(clean.targets())
        for f in keep:
            self.assertTrue((self.root / f).exists())
        for f in move:
            self.assertFalse((self.root / f).exists())
            self.assertEqual((dest / "files" / f).read_text(), "sample")

    def test_rollback_and_link(self):
        files = [self.file("S2_hip/gemm_old.hip"), self.file("S3_asm/gemm_old.s")]
        move = shutil.move

        def fail(src, dst):
            if src == files[1]:
                raise OSError("injected error")
            return move(src, dst)

        with patch.object(clean.shutil, "move", side_effect=fail), self.assertRaises(OSError):
            clean.archive(files)
        self.assertTrue(all(f.is_file() for f in files))
        (self.root / "S5_isaOpt").mkdir(exist_ok=True)
        (self.root / "S5_isaOpt/out").symlink_to(self.base)
        with self.assertRaises(ValueError):
            clean.targets()

    def test_cache_host_link_is_local_only(self):
        host = self.file("S3_asm/.build/pair/host")
        link = host.parent / "trial/host"
        link.parent.mkdir()
        link.symlink_to(host)
        self.assertIn(self.root / "S3_asm/.build", clean.targets())
        link.unlink()
        link.symlink_to(self.file("external/host"))
        with self.assertRaises(ValueError):
            clean.targets()

    def test_purge_opt_in(self):
        src = self.file("S3_asm/gemm_old.s")
        keep = self.file("S3_asm/bench.cpp")
        with patch.object(sys, "argv", ["workflow/clean.py"]):
            clean.main()
        self.assertTrue(src.exists())
        with patch.object(sys, "argv", ["workflow/clean.py", "--purge"]):
            clean.main()
        self.assertFalse(src.exists())
        self.assertTrue(keep.exists())

    def test_resume_invalidates_only_downstream(self):
        done = {s: s for s in workflow.STEPS}
        state = dict(done=done, asm="old", isa_opt="old", frozen=[])

        def fp(state, s):
            return "change" if s == "bench" else s

        with patch.object(workflow, "fingerprint", side_effect=fp):
            workflow.resume(state)
        self.assertEqual(list(done), ["design", "hip", "hip_impl", "generate", "verify"])
        self.assertNotIn("asm", state)
        self.assertNotIn("isa_opt", state)
        state["frozen"] = ["design", "hip"]
        with (
            patch.object(
                workflow, "fingerprint", side_effect=lambda state, k: "x" if k == "hip" else k
            ),
            self.assertRaisesRegex(ValueError, "只读"),
        ):
            workflow.resume(state)

    def test_repeat_trace(self):
        for step in ("hip", "verify", "ttrace"):
            d = self.root / step
            self.file(step + "/att/ui/code.json")
            self.file(step + "/impl.md")
            self.file(step + "/ttrace.json")
            validate.retire_results(d, step)
            self.assertFalse((d / "att").exists())
            self.assertFalse((d / "impl.md").exists())
            self.file(step + "/att/ui/code.json")
            self.assertEqual(len(list((d / "att").rglob("code.json"))), 1)
            self.assertEqual(len(list(d.glob("previous-*/att/ui/code.json"))), 1)

    def test_versioned_selection(self):
        plan = "a" * 64
        here = self.root / "S5_isaOpt"
        first = handoff.selection_path(here, plan, "b" * 64)
        first.mkdir(parents=True)
        save(first / "manifest.json", dict(evidence_sha256="b" * 64))
        self.assertEqual(handoff.selection_path(here, plan, "b" * 64), first)
        second = handoff.selection_path(here, plan, "c" * 64)
        self.assertEqual(second, here / "selected/versions" / ("c" * 64) / plan)

    def test_pin_scope_and_stale_kernel(self):
        key = "s_abc"
        plan = self.file(
            "S1_design/plans/test.json",
            json.dumps(
                dict(
                    validation_order=[key], candidates=[dict(symbol=key, kernel_symbol="gemm_unit")]
                )
            ),
        )
        src = self.file("S2_hip/gemm_unit.hip")
        self.file("S3_asm/kernels/gemm_unit.s")
        self.file("S3_asm/kernels/gemm_unit.flat.s")
        self.file("S1_design/plans/test.pipeline.json")
        d = Path("S3_asm/report") / sha(plan) / key
        self.file(d / "hip.json", json.dumps(dict(source_sha256=sha(src))))
        for name in ("verify", "flat"):
            self.file(d / (name + ".json"), json.dumps(dict(source_sha256=sha(src))))
        self.file(d / "flat.co")
        self.file(
            d / "ttrace.json", json.dumps(dict(att=dict(directory=str(self.root / d / "att"))))
        )
        for f in ["bench.json", "gap.json", "impl.md", "verified.co", "att/x"]:
            self.file(d / f)
        sel = self.file("S5_isaOpt/selected/plan/x").parent
        inputs = {str(p): snapshot(p) for p in handoff.dependencies(plan, [key], sel)}
        job = dict(input_schema=2, inputs=inputs, plan=str(plan), selected=str(sel), queue=[key])
        self.file("S5_isaOpt/runs/another-run/meta")
        self.file("S3_asm/.build/other")
        handoff.check_pins(self.root, job, {})
        src.write_text("new")
        with self.assertRaisesRegex(ValueError, "stale source"):
            handoff.check_pins(self.root, job, {})


def test_asm_output_namespaces(tmp_path):
    from asm_opt.core import safe
    import pytest

    for name in ("runs/job", "selected/hash"):
        assert safe(tmp_path / "asm" / name) == tmp_path / "asm" / name
    for name in ("gemm.s", "report/test", "templates/new", "runs/../base", "selected/asm/base"):
        with pytest.raises(ValueError, match="protected path"):
            safe(tmp_path / "asm" / name)
