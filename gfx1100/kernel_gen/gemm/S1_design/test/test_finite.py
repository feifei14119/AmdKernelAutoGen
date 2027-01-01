"""Offline invariants for geometry, traffic and finite-launch timing."""

import unittest
from dataclasses import replace

from dag_fixture import program
from gemm_memory import pack_row
from gemm_model import evaluate_pipeline
from gemm_pipeline import analyze_resources
from gemm_types import Problem, Tile
from hardware import PROFILE_PATH, load_profile
from scheduler.model import service_end
from scheduler.verifier import verify


class LaunchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hw = load_profile(PROFILE_PATH)
        cls.p = Problem(576, 768, 8192, "fp16", "rcr", (0, 0, 0))
        cls.t = Tile(2, 2, 2, 2, 32, True, 0, False, 2, 2, 4, 1, 2, "auto")

    def score(self, tile, problem=None):
        ir = program(problem or self.p, tile, self.hw)
        return evaluate_pipeline(ir, self.hw)

    def test_shared_channel_at_first_consumption(self):
        # One TileK. Both writes precede publication, both reads precede
        # the first WMMA. There is no subsequent tile to hide either pair.
        p = replace(self.p, k=32)
        tile = replace(self.t, repeat_m=3, repeat_n=3, lds_buffers=2)
        ir = program(p, tile, self.hw)
        old = evaluate_pipeline(ir, self.hw)
        new = evaluate_pipeline(ir, dict(self.hw, bound_revision=3))
        self.assertEqual(old, evaluate_pipeline(ir, dict(self.hw, bound_revision=2)))
        self.assertEqual(old["coreloop"], new["coreloop"])
        self.assertEqual(old["launch"]["services"], new["launch"]["services"])
        costs = new["launch"]["services"]
        # One write pair + two read pairs per TileK. Only the first
        # read pair must complete before computation may start.
        ready = self.hw["chase_cycles"]["DRAM"] + 2
        required = costs["LDS"] - new["coreloop"]["lds_wave"]["cycles"] / 2
        rest = costs["同步"] + costs["计算"] + costs["显存写"]
        self.assertAlmostEqual(new["launch"]["chain_cycles"], ready + required + rest)
        self.assertLess(old["launch"]["chain_cycles"], new["launch"]["chain_cycles"])
        with self.assertRaises(ValueError):
            evaluate_pipeline(ir, dict(self.hw, bound_revision=99))

    def test_shared_channel_releases(self):
        self.assertEqual(service_end(0, [(100, 10), (0, 5)]), 110)
        self.assertEqual(service_end(0, [(100, 10), (0, 105)]), 115)
        self.assertEqual(service_end(130, [(100, 10), (0, 105)]), 130)

    def test_equal_unrolled_costs_ignore_independent_order(self):
        hw = dict(self.hw, bound_revision=3)
        ir = program(self.p, replace(self.t, panels_per_batch=2), hw)
        before = evaluate_pipeline(ir, hw)
        body = ir["phases"]["coreloop"]
        i, j = [k for k, x in enumerate(body) if x["op"] == "ds_read" and x["id"][1:] == [1, 1]]
        body[i], body[j] = body[j], body[i]
        analyze_resources(ir, hw)
        verify(ir)
        after = evaluate_pipeline(ir, hw)
        self.assertEqual(after["coreloop"]["bound"], before["coreloop"]["bound"])
        self.assertEqual(after["launch"], before["launch"])

    def test_unequal_unrolled_costs_include_only_actual_tail(self):
        hw = dict(self.hw, bound_revision=3)
        tile = replace(self.t, panels_per_batch=2, lds_buffers=2)
        for n in (1, 2, 3, 20, 101):
            ir = program(replace(self.p, k=n * tile.bk), tile, hw)
            before = evaluate_pipeline(ir, hw)
            loop = before["coreloop"]
            self.assertEqual(loop["bound"]["period_tiles"], 1)
            # Charge seven extra passes for only A's second sub-K read
            # in odd-numbered TileKs. There are eight equal reads per pair.
            op = next(s for s in ir["phases"]["coreloop"] if s["id"] == ["read_A", 1, 1])
            op["bank_factor"] = 8
            analyze_resources(ir, hw)
            verify(ir)
            new = evaluate_pipeline(ir, hw)
            extra = 7 * loop["lds_wave"]["cycles"] / 8
            self.assertEqual(new["coreloop"]["bound"]["period_tiles"], 2)
            self.assertAlmostEqual(
                new["coreloop"]["service_cycles"]["LDS"], loop["service_cycles"]["LDS"] + extra
            )
            self.assertAlmostEqual(
                new["launch"]["services"]["LDS"], before["launch"]["services"]["LDS"] + (n // 2) * extra
            )
            self.assertEqual(new["launch"]["global_load_steps"], 2 * n)
            if n == 101:
                self.assertGreater(new["launch"]["skipped_rounds"], 0)

    def test_xor_stays_inside_each_panel(self):
        for rows in (4, 12, 16, 20, 48, 96):
            for chunks in (2, 4, 8, 16):
                for q in range(chunks):
                    self.assertCountEqual((pack_row(r, q, rows, chunks) for r in range(rows)), range(rows))

    def test_regrouping_does_not_create_cache_hits(self):
        a = self.score(self.t)
        for n in (2, 3, 4):
            b = self.score(replace(self.t, panels_per_batch=n))
            for field in ("gl1_tg", "gl2_chip", "dram_chip"):
                self.assertAlmostEqual(a["coreloop"][field]["bytes"], b["coreloop"][field]["bytes"] / n)
            self.assertAlmostEqual(a["coreloop"]["rate_Tops"], b["coreloop"]["rate_Tops"])
            self.assertAlmostEqual(a["model_us"], b["model_us"])

    def test_physical_panel_identity(self):
        a = self.score(replace(self.t, stagger=0))
        b = self.score(self.t)
        self.assertLess(a["coreloop"]["gl2_chip"]["bytes"], b["coreloop"]["gl2_chip"]["bytes"])

    def test_structured_bandwidth_is_used(self):
        import json

        from hardware import resolve_profile

        record = json.loads(PROFILE_PATH.read_text())
        rows = []
        for group, size, width in (
            ("gl2", 4, 16),
            ("infinity", 64, 16),
            ("dram", 256, 16),
            ("width", 256, 4),
        ):
            for op in ("read", "write"):
                rows.append(
                    dict(
                        group=group,
                        op=op,
                        engine="kernel",
                        width=width,
                        stride=width,
                        threads=256,
                        align=0,
                        bytes=size << 20,
                        gbps=1000 + len(rows),
                    )
                )
        device = record["captures"]["lds"]["samples"]["device"]
        record["captures"]["bandwidth"] = {"samples": dict(device=device, rows=rows)}
        profile = resolve_profile(record)
        self.assertEqual(profile["gl2_read_GBs"], 1000)
        self.assertEqual(profile["mall_write_GBs"], 1003)
        self.assertEqual(profile["dram_read_GBs"], 1004)
        self.assertEqual(profile["scalar_read_GBs"], 1006)
        rows[4]["gbps"] = 0
        with self.assertRaisesRegex(ValueError, "dram_read_GBs"):
            resolve_profile(record)
