"""Offline tests against the frozen B-series inputs and portable receipts."""

import tempfile
import unittest
from S5_isaOpt.test.historical import Historical, legacy_config
from pathlib import Path
from shutil import copytree

from asm_opt.analysis import dependencies
from asm_opt.comparison import compare
from asm_opt.core import read, save, sha
from asm_opt.frontend import parse
from asm_opt.micro.profile import Profile
from asm_opt.isa import FP16_WMMA as WM
from asm_opt.micro.search import explore
from asm_opt.plugin import load

from workflow.handoff import baselines
from S5_isaOpt.engine import decision
from S5_isaOpt.optimize import HERE, PROFILE, ROOT
from S5_isaOpt.selection import export, verify

PLAN = "eb2bf095285a8d7ae82f5f2c219ee442417a1af2ac7332911ee3070a6b1b2dfd"
CONFIG = legacy_config(read(HERE / "config/default.json"))
ASM = ROOT / "S3_asm/kernels"
L2 = HERE / "selected" / PLAN


class Search(unittest.TestCase):
    def test_calibration(self):
        model = Profile(PROFILE)
        self.assertEqual(model.info["steady"], dict(cases=84, scored=84, exact=84))
        self.assertEqual((model.info["f16"]["exact"], model.info["f16"]["rows"]), (2897, 2962))
        self.assertEqual(model.info["random"], dict(exact=204, rows=2732))
        w = WM + " v[16:23], v[0:7], v[8:15], v[16:23]\n"
        self.assertEqual(model.score(parse(w * 2).code)["coverage"], "supported")
        mixed = parse(w + "s_waitcnt lgkmcnt(0)").code
        self.assertIsNone(model.score(mixed)["interval"])
        self.assertEqual(model.score(mixed)["coverage"], "partial")
        self.assertEqual(Profile(HERE).score(mixed)["coverage"], "unsupported")

    @unittest.skipUnless(__import__("os").getenv("GEMM_TEST_ASM"), "verified plan required")
    def test_strategies(self):
        import os
        plan = Path(os.environ["GEMM_TEST_ASM"])
        p, version = load(ROOT / "asm_opt_plugin/l2")
        row = baselines(plan)[0]
        program = parse((ASM / row["source"]).read_text())
        ctx = dict(parent=row, plan=plan)
        with self.assertRaises(ValueError):
            p.identify(program, ctx | dict(parent=row | dict(slots=42)))
        p.identify(program, ctx)
        graph = dependencies(program, p.constraints(program))
        domain = Historical(p).domain(graph)
        families = ["split_6", "split_4_036", "first_use", "output_order"]
        archive = explore(
            program, graph, domain, Profile(None), CONFIG | dict(families=families), p.check
        )
        self.assertEqual({v["family"] for v in archive["legal"]}, set(families))
        self.assertFalse(archive["rejected"])


class Verdict(unittest.TestCase):
    def test_historical_latency_audit_gates(self):
        policy = dict(CONFIG["policy"], primary="latency_us")

        def record(ratio):
            return compare([[10 * ratio, 10]] * policy["confirm_pairs"], policy)

        win = record(1.02)
        aa = record(1)
        t = dict(
            aa=aa, confirm=win, replicate=win, asm=win, series=dict(policy=policy, rows=[aa] * 4)
        )
        self.assertEqual(decision(t, 9), "WIN")
        self.assertEqual(decision(t, 11), "REVIEW_BOUND")
        self.assertEqual(decision(t | dict(aa=win), 9), "NOISY")
        self.assertEqual(decision(t | dict(asm=aa), 9), "INCONCLUSIVE")
        self.assertEqual(decision(t | dict(replicate=record(0.98)), 9), "LOSS")
        self.assertEqual(
            decision(t | dict(series=dict(policy=policy, rows=[record(0.985)])), 9),
            "NONINFERIORITY_UNPROVEN",
        )

    def test_no_offline_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            save(folder / "run.json", dict(gpu=False))
            with self.assertRaises(ValueError):
                export(folder)

    @unittest.skipUnless(L2.is_dir(), "selected fixtures absent")
    def test_selected(self):
        rows = verify(L2)
        for row in rows:
            ref = read(L2 / row["report"])["l1"]
            if row["status"] != "WIN":
                self.assertEqual(row["source_sha256"], ref["source_sha256"])
        with tempfile.TemporaryDirectory() as tmp:
            folder = copytree(L2, Path(tmp) / PLAN)
            m = read(folder / "manifest.json")
            row = m["candidates"][0]
            f = folder / row["report"]
            detail = read(f)
            detail["timings"]["confirm"]["samples"][0][0] = 0
            save(f, detail)
            row["report_sha256"] = sha(f)
            save(folder / "manifest.json", m)
            with self.assertRaisesRegex(ValueError, "timing"):
                verify(folder)
