import json
import tempfile
import unittest
from pathlib import Path

from gemm_strategies import geometry, load_strategies, peak_axes


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.rules = load_strategies()

    def test_peak_instruction_multiples(self):
        rule = dict(self.rules["peek-perf"], waves_per_tg=[4, 8, 12, 16])
        for dtype in ("fp16", "bf16", "int8"):
            grids, repeats, widths = peak_axes(rule, dtype, {})
            self.assertEqual({m * n for m, n in grids}, {4, 8, 12, 16})
            self.assertEqual(len(grids), 18)
            self.assertIn((3, 4), grids)
            self.assertEqual(len(repeats), 64)
            self.assertEqual(widths, list(range(16, 129, 16)))
            self.assertEqual(len(set(geometry(rule, dtype, {}))), 18 * 64 * 8)
            exact = dict(waves_per_tg=12, waves_m=3, wave_m=48, wave_n=32, tile_k=80)
            self.assertEqual(list(geometry(rule, dtype, exact)), [((3, 4), (3, 2), 80)])
            for bad in (dict(waves_per_tg=6), dict(wave_m=17), dict(tile_k=8)):
                self.assertFalse(list(geometry(rule, dtype, bad)))
        self.assertEqual(peak_axes(rule, "fp32", {})[2], [16, 32, 64, 128])
        self.assertEqual(peak_axes(rule, "fp32", dict(wave_m=12, wave_n=32))[1], [(3, 4)])

    def test_custom_peak_axes_and_validation(self):
        wmma = dict(repeat_m=[2, 3], repeat_n=[1], repeat_k=[3, 7])
        fma = dict(repeat_m=[1], repeat_n=[3], repeat_k=[8, 12])
        rule = dict(self.rules["peek-perf"], waves_per_tg=[6], instructions=dict(wmma=wmma, fma=fma))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "custom.json"

            def load(**overrides):
                path.write_text(json.dumps({"custom": {**rule, **overrides}}))
                return load_strategies(path)["custom"]

            loaded = load()
            grids = [(1, 6), (2, 3), (3, 2), (6, 1)]
            for dtype in ("bf16", "fp16", "int8"):
                self.assertEqual(peak_axes(loaded, dtype, {}), (grids, [(2, 1), (3, 1)], [48, 112]))
            self.assertEqual(peak_axes(loaded, "fp32", {}), (grids, [(1, 3)], [8, 12]))
            for key, invalid in (
                ("waves_per_tg", [33]),
                ("repeat_m", [2]),
                ("fp32_bk", [32]),
                ("tile_k_multipliers", [1]),
                ("bk", [48]),
                ("wave_repeat", [[1, 1]]),
            ):
                with self.assertRaisesRegex(ValueError, key):
                    load(**{key: invalid})
            for key, invalid in (("repeat_m", [0]), ("repeat_n", []), ("repeat_k", [True])):
                with self.assertRaisesRegex(ValueError, key):
                    load(instructions={"wmma": {**wmma, key: invalid}})
            with self.assertRaisesRegex(ValueError, "repeat_k"):
                load(instructions={"fma": dict(repeat_m=[1], repeat_n=[1])})
            with self.assertRaisesRegex(ValueError, "instructions.fma"):
                peak_axes(load(instructions={"wmma": wmma}), "fp32", {})


def test_packed_register_envelope():
    from gemm_strategies import packed_repeats

    for limit in (32, 64, 96, 224, 256):
        got = {tuple(p) for p in packed_repeats(limit)}
        want = {
            (u, v)
            for u in range(1, 1 + limit // 8)
            for v in range(1, 1 + limit // 8)
            if 8 * u * v + 8 * min(u, v) + 8 <= limit
        }
        assert got == want
        assert got == {(v, u) for u, v in got}


def test_repeat_ranges_and_explicit_shapes(tmp_path):
    from gemm_strategies import packed_repeats

    rule = dict(
        mode="peek-perf",
        prefetch_tiles=[2],
        waves_per_tg=[4, 8],
        bk=[16, 32],
        lds_buffers=[2],
        wave_repeat="packed-fp16",
    )
    path = tmp_path / "space.json"
    path.write_text(json.dumps({"auto": rule}))
    resolved = load_strategies(path)["auto"]
    assert resolved["wave_repeat"] == packed_repeats(256)
    assert "wave_repeat" not in load_strategies(path, dtype="fp32")["auto"]
    assert not peak_axes(resolved, "fp16", dict(wave_m=17))[1]
    exact = dict(wave_m=16, wave_n=16, waves_per_tg=8, tile_k=16)
    assert peak_axes(resolved, "fp16", exact)[1:] == ([(1, 1)], [16])
    rule.update(ranges=[dict(wave_repeat=[[2, 5]]), dict(wave_repeat=[[5, 1]])])
    path.write_text(json.dumps({"correlated": rule}))
    from gemm_strategies import catalog_ranges

    entries = list(catalog_ranges(load_strategies(path)["correlated"]))
    assert [peak_axes(e, "fp16", {})[1] for e in entries] == [[(2, 5)], [(5, 1)]]
