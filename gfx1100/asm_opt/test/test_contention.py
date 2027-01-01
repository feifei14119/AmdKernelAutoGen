"""CPU checks for opt-in four-wave b128 diagnostics."""

from copy import deepcopy
from unittest import TestCase

from asm_opt.frontend import parse
from asm_opt.test.contention import diagnose
from asm_opt.test.att_reference import evaluate
from asm_opt.micro.profile import Profile
from asm_opt.test.test_dynamic import PROFILE
from asm_opt.test.test_micro import D0, D1, LG


def capture():
    samples = dict(
        arch="gfx1100",
        wave=32,
        grid=48,
        waves_per_tg=4,
        traces_per_case=24,
        shader_samples_per_case=192,
        rows={},
        quality=dict(attempts=3, failed={}, series={}),
    )
    # Different read/write tails catch accidental substitution of a constant.
    for op, n, gap in (("v_mov_b32_e32", 64, 1), ("read16", 32, 16), ("write16", 32, 15)):
        samples["quality"]["series"][op] = dict(selected=2, accepted=3, rejected={})
        samples["rows"][op] = {
            "16": dict(shader_ticks=16 * gap),
            str(n): dict(
                shader_ticks=n * gap,
                tail_gap=gap,
                issue_offsets=[i * gap for i in range(n)],
                last_issue=(n - 1) * gap,
            ),
        }
    return dict(samples=samples)


class Contention(TestCase):
    def setUp(self):
        self.model = Profile(PROFILE)
        self.launch = dict(arch="gfx1100", wave=32, grid=48, threads=128)
        self.cfg = dict(warmup=2, max_periods=10)
        self.domain = dict(loops=[dict(name="body", positions=[0, 1, 2], period=1)])
        self.code = parse("\n".join([D0, D1, LG]))
        self.args = (self.code, self.domain, [0, 1, 2], {})

    def run_case(self, probe, **changes):
        return diagnose(*self.args, self.model, self.cfg, probe, **{**self.launch, **changes})

    def test_different_spacing_without_mutation(self):
        before = deepcopy(self.model.params)
        reference = evaluate(*self.args, self.model, self.cfg)
        result = self.run_case(capture())
        self.assertEqual(result["single"]["paths"], reference["paths"])
        self.assertEqual(result["four"]["interval"] - result["single"]["interval"], 15)
        self.assertEqual(result["spacing"], {"ds_load_b128": 16, "ds_store_b128": 15})
        self.assertNotIn("priority", result)
        self.assertEqual(self.model.params, before)
        self.assertEqual(evaluate(*self.args, self.model, self.cfg), reference)

    def test_mixed_store(self):
        p = parse("\n".join([D0, "ds_store_b128 v50, v[64:67]", LG]))
        self.args = (p, self.domain, [0, 1, 2], {})
        result = self.run_case(capture())
        self.assertEqual(result["four"]["interval"] - result["single"]["interval"], 12)

    def test_no_extrapolation(self):
        for changed in (dict(threads=256), dict(wave=64), dict(arch="gfx942"), dict(grid=96)):
            result = self.run_case(capture(), **changed)
            self.assertIsNone(result["four"])
            self.assertIsNotNone(result["single"]["interval"])
        self.model = Profile(None)
        result = self.run_case(capture())
        self.assertIsNone(result["four"])
        self.assertIsNone(result["single"]["interval"])

    def test_reject_bad_capture(self):
        for path, bad in [
            (["waves_per_tg"], 8),
            (["quality", "series", "write16", "accepted"], 2),
            (["rows", "read16", "32", "tail_gap"], float("nan")),
            (["rows", "read16", "32", "shader_ticks"], 1),
            (["rows", "write16", "32", "issue_offsets"], [0]),
            (["rows", "v_mov_b32_e32", "64", "tail_gap"], 2),
            (["rows", "write16"], {}),
        ]:
            with self.subTest(path=path):
                probe = capture()
                target = probe["samples"]
                for k in path[:-1]:
                    target = target[k]
                target[path[-1]] = bad
                self.assertIsNone(self.run_case(probe)["four"])
        self.assertIsNone(self.run_case(None)["four"])

    def test_unmatched_lgkm(self):
        p = parse("\n".join([D0, "ds_load_b32 v12, v50", LG]))
        self.args = (p, self.domain, [0, 1, 2], {})
        self.assertIsNone(self.run_case(capture())["four"])
