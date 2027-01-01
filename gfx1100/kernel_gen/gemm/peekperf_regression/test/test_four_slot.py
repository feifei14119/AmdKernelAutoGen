import unittest

from peekperf_regression import deliver
from S5_isaOpt.engine import decision
from asm_opt.core import require
from asm_opt.comparison import compare
from asm_opt.core import read, sha

DATA = deliver.ROOT / "peekperf_regression/history/experiments/four_slot"


KEY = "s_a61decf98a3fbba1"


def relocate(p, prefix, ahead, remaining):
    require(0 <= remaining <= 12 and 0 <= prefix <= 9, "invalid compute prefix")
    lines = p.lines.copy()
    # All normal and tail paths reconverge at comp0 without updating the
    # accumulator or frag0. Move its prefix before the three-way branch.
    for label, first in p.labels.items():
        if label.startswith(".Lcomp0") and prefix:
            predicate = first - 35
            require(
                p.code[predicate].op == "s_cbranch_scc1"
                and all(x.kind == "wmma" for x in p.code[first : first + 9]),
                "different loop",
            )
            segment = list(range(first, first + prefix))
            i = lines.index(first)
            require(lines[i : i + prefix] == segment, "label inside compute")
            del lines[i : i + prefix]
            loads = [j for j in range(first - 48, predicate) if p.code[j].op == "ds_load_b128"]
            require(
                len(loads) == 12 and p.code[first - 49].text == "s_waitcnt lgkmcnt(0)",
                "unexpected fragment loads",
            )
            i = lines.index(loads[-remaining] if remaining else predicate)
            lines[i:i] = segment
    if ahead:
        # Form and issue the second B load before the first publication.
        # VM waits stay unchanged, so this first wait now also covers B0.
        i = lines.index(208)
        require(lines[i : i + 10] == list(range(208, 218)), "different prologue")
        lines[i : i + 10] = lines[i + 4 : i + 10] + lines[i : i + 4]
    return lines


class Experiment(unittest.TestCase):
    def test_samples_and_selection(self):
        proof = read(DATA / "proof.json")
        policy = proof["settings"]["config"]["policy"]
        review = next(r for r in read(DATA / "repriced.json")["rows"] if r["symbol"] == KEY)
        for i in (1, 2, 3):
            rows = read(DATA / f"round{i}.json")
            self.assertLessEqual(8 * len(rows), policy["max_confirmations"])
            for key, r in rows.items():
                t = r["timings"]
                for v in [t["confirm"], t["replicate"], t["aa"], t["asm"], *t["series"]["rows"]]:
                    for k, val in compare(v["samples"], policy).items():
                        self.assertEqual(val, v[k])
                self.assertEqual(decision(t, review["before"]["native_us"]), r["status"])
                if key == "prefix6":
                    self.assertEqual(r["source"], sha(DATA / "prefix6.s"))
                    self.assertEqual(r["co"], proof["prefix6/verify_parent"]["co_sha256"])
                    self.assertEqual(r["status"], "WIN")

    def test_revised_deliveries(self):
        proof = read(DATA / "paired.json")
        for name in ("default", "targeted"):
            r = deliver.verify(DATA / name)["kernels"][0]
            self.assertEqual(r["level"], "L1")
            self.assertEqual(r["co_sha256"], proof["revised"]["co"])
            self.assertEqual(r["source_sha256"], proof["revised"]["source"])
        self.assertEqual(proof["verification"]["identity"]["base"], proof["original"]["co"])
        self.assertEqual(proof["verification"]["identity"]["co"], proof["revised"]["co"])
        for tag in ("aa", "confirm", "replicate", "series"):
            rec = proof[tag]
            self.assertEqual(rec["identity"]["base"], proof["original"]["co"])
            self.assertEqual(
                rec["identity"]["co"], proof["original" if tag == "aa" else "revised"]["co"]
            )
            for row in rec["rows"]:
                for k, v in compare(row["samples"], rec["policy"]).items():
                    self.assertEqual(row[k], v)
                if tag == "series":
                    self.assertGreaterEqual(
                        row["interval"][0], rec["policy"]["regression_ratio_floor"]
                    )
                else:
                    self.assertEqual(row["verdict"], "INCONCLUSIVE" if tag == "aa" else "WIN")

    def test_reject_cut_outside_fragment(self):
        for n, k in ((10, 0), (1, 13), (-1, 1)):
            with self.assertRaises(ValueError):
                relocate(None, n, False, k)

    def test_binary_reductions(self):
        for d in [*range(1, 64), 2**25, 2**26 - 1]:
            for x in [0, 1, d - 1, d, d + 1, 3 * d, 4 * d - 1, 7 * d, 8 * d - 1, 8 * d, 2**32 - 1]:
                if x >> 3 < d:
                    y = x
                    for shift in (2, 1, 0):
                        if y >= d << shift:
                            y -= d << shift
                    self.assertEqual(y, x % d)
                if d & (d - 1) == 0:
                    self.assertEqual((x >> (d.bit_length() - 1), x & (d - 1)), divmod(x, d))
