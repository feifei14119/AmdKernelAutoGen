"""CPU regression coverage for the HIP/ASM K16 fragment mapping."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from S3_asm.fragment import Mapping, admit, emit, layout, render
from S3_asm.generate import StaticInput, Unsupported


def inputs(a, b, side=""):
    m, n = len(a), len(b)
    shape = [32 * m, 32 * n, 32]
    slots = 2 if side else 0
    c = dict(
        problem=dict(dtype="fp16", layout="rcr"),
        kernel_symbol="gemm_test",
        threads=128,
        grid=6,
        lds=4096 * {"A": m, "B": n, "": 0}[side],
    )
    p = dict(
        grid=6,
        staged=side,
        fragment_depths=dict(A=a, B=b),
        wave_repeat_mn=[m, n],
        block_mnk=shape,
        wave_grid_mn=[2, 2],
        wave_mn=[16 * m, 16 * n],
        waves_per_tg=4,
        sub_k=16,
        tiles_per_round=1,
        stagger=0,
        m_fast=False,
        fragment_sets=max(a + b),
        instruction="v_wmma_f32_16x16x16_f16",
        allocation_policy="dedicated",
        copy_pack_bytes=16,
        lds_layout="xor16" if side else "none",
        lds_pad=0,
        lds_slots=slots,
        copy_slots=slots,
        prefetch_tiles=slots,
        launch_contract=dict(tile=shape, shape="full_tiles", offset_bits=32, ld_multiple=[8, 8, 1]),
    )
    return StaticInput(c, p, 32, slots)


class Fragments(TestCase):
    def test_design_only(self):
        b = inputs([2] * 5, [2] * 3)
        b.pipe["rings"] = {}
        with self.assertRaises(Unsupported):
            admit(b)

    def test_rotation(self):
        for b, period, vgpr in [
            (inputs([3] * 3, [3] * 3), 3, 224),
            (inputs([2] * 5, [2] * 3), 1, 256),
            (inputs([2] * 4, [2] * 3 + [1]), 1, 256),
            (inputs([1, 4], [3, 2]), 6, 120),
            (inputs([1], [1]), 1, 32),
            (inputs([2] * 3, [2] * 2, "A"), 2, 168),
            (inputs([2] * 2, [2] * 3, "B"), 2, 168),
        ]:
            with self.subTest(spec=b.pipe), TemporaryDirectory() as temp:
                r = Mapping(admit(b))
                self.assertEqual((r.period, r.vgpr), (period, vgpr))
                h = render(b, "hip")
                p, flat = emit(b, Path(temp))
                proof = layout(b, h, p.source)
                self.assertEqual(proof["outputs"], r.m * r.n * 1024)
                self.assertEqual(proof["lds_bytes"], b.cand["lds"])
                self.assertEqual(p.labels, flat.labels)
                self.assertEqual(flat.source.count("s_cbranch_scc1 .Lperiod"), 1)
                self.assertEqual(flat.source.count("v_wmma_"), 4 * period * r.m * r.n)
                self.assertEqual(flat.source.count("s_barrier"), (period + 1) if r.staged else 0)
                self.assertEqual(h.count("__builtin_amdgcn_wmma_"), r.m * r.n)
                with self.assertRaises(ValueError):
                    layout(b, h, p.source.replace("s_barrier" if r.staged else "v_wmma_", "s_nop"))

    def test_wait_counts(self):
        # Check completion independently from Mapping.wait() with an ordered
        # queue of individual 16 byte requests and immediate-previous reuse.
        for b in [inputs([2, 2, 1], [2, 2]), inputs([4, 4], [3, 3]), inputs([2, 3], [4, 1])]:
            r = Mapping(admit(b))
            queue = []
            for t in range(4 * r.period):
                if r.wait():
                    queue = queue[-r.wait() :]
                else:
                    queue.clear()
                self.assertFalse(any(target == t for _, target in queue))
                for f in sorted(r.direct, key=lambda x: x.depth):
                    queue.extend([(f, t + f.depth - 1)] * 2)
                if r.late:
                    queue = queue[-2 * len(r.early) :]
                    self.assertFalse(any(target == t for _, target in queue))

    def test_fail_closed(self):
        for b in [
            inputs([2] * 4, [2] * 4),
            inputs([0], [1]),
            inputs([1], [5]),
            inputs([1], [2], "A"),
        ]:
            with self.assertRaises(Unsupported):
                admit(b)
        for key, value in [
            ("stagger", 1),
            ("wave_grid_mn", [1, 4]),
            ("copy_slots", 2),
            ("allocation_policy", "shared"),
        ]:
            b = inputs([3], [3])
            b.pipe[key] = value
            with self.assertRaises(Unsupported):
                admit(b)
