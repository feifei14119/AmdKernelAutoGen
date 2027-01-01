import json
import tempfile
import unittest
from pathlib import Path

from peekperf_regression.att_gaps import analyze, summarize


def group(tag, *events):
    return dict(tag=tag, events=list(events))


def diagnostic():
    # [10, 40) is the selected interval. The first store covers [9, 18),
    # including four ticks of the apparent gap between barrier and DS.
    wmma = "v_wmma_f32_16x16x16_f16 v[8:15], v[0:7], v[0:7], v[8:15]"
    tiles = [
        [
            group("write", [0, 9, 0, 9, "ds_store_b128 v1, v[2:5]"]),
            group("acc", [1, 10, 0, 1, wmma]),
            group("sync", [2, 13, 2, 3, "s_barrier"]),
            group("read", [3, 28, 4, 5, "ds_load_b128 v[2:5], v1"]),
        ],
        [
            group("ready", [4, 33, 3, 4, "s_waitcnt lgkmcnt(0)"]),
            group("acc", [5, 40, 1, 2, wmma]),
            group("sync", [6, 100, 0, 1, "s_barrier"]),
        ],
    ]
    return dict(
        unit="ATT ticks",
        complete=1,
        samples=[dict(wave="w0", q=0, interval=30)],
        waves=[dict(wave="w0", high_wave=0, tiles=tiles)],
    )


class Gaps(unittest.TestCase):
    def test_anchor_clipping_and_adjacent_pairs(self):
        x = summarize(diagnostic())
        self.assertEqual((x["windows"], x["median_interval"]), (1, 30))
        self.assertEqual(x["median_uncovered"], 6 + 1 + 5)
        self.assertEqual(len(x["transitions"]), 4)
        top = x["transitions"][0]
        self.assertEqual((top["before"], top["after"]), ("s_barrier", "ds_load_b128"))
        self.assertEqual((top["stall"], top["issue_delta"], top["gap"]), (2, 15, 10))
        self.assertEqual(x["transitions"][1]["before"], "s_waitcnt lgkmcnt(0)")

    def test_paths_stay_separate(self):
        d = diagnostic()
        d["waves"].append(dict(d["waves"][0], wave="w1", high_wave=1))
        d["samples"].append(dict(d["samples"][0], wave="w1"))
        d["complete"] = 2
        x = summarize(d)
        self.assertEqual(x["windows"], 2)
        self.assertEqual([r["path"] for r in x["transitions"][:2]], [0, 1])

    def test_bad_anchors_or_units(self):
        for change in (dict(unit="sclk"), dict(samples=[dict(wave="w0", q=0, interval=31)])):
            with self.assertRaises(ValueError):
                summarize(diagnostic() | change)

    def test_read_only_tested_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("baseline", "l1", "candidates/abc"):
                dest = folder / name
                dest.mkdir(parents=True)
                (dest / "diagnostics.json").write_text(json.dumps(diagnostic()))
            self.assertEqual(set(analyze(folder, "abc")), {"asm", "l1", "l2"})
