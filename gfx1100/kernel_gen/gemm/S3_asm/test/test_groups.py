import itertools
import tempfile
import unittest
from pathlib import Path

from asm_opt.analysis import dependencies
from asm_opt.core import Edge, Group, safe
from asm_opt.frontend import parse
from asm_opt.group.macros import specialize
from asm_opt.group.proof import certify
from asm_opt.group.schedule import next_batch, schedules


class Groups(unittest.TestCase):
    def test_exhaustive(self):
        names = list("ABCD")
        win = {k: dict(span=4, earliest=3, latest=12, ready_after=9, deadline=14) for k in names}
        for edges in ([], [("A", "B")], [("C", "A"), ("A", "B")]):
            result = schedules(names, edges, win)
            expected = {
                p
                for p in itertools.permutations(names)
                if all(p.index(a) < p.index(b) for a, b in edges)
            }
            self.assertEqual(expected, {v["names"] for v in result["orders"]})
        self.assertEqual(result["earliest"]["B"], 11)
        self.assertEqual(result["latest"]["C"], 4)
        with self.assertRaises(ValueError):
            schedules(names, [("A", "B"), ("B", "A")], win)

    def test_next_batch(self):
        pool = [
            dict(id=str(i), order=list(order), penalty=0)
            for i, order in enumerate(itertools.permutations("ABC"))
        ]
        self.assertEqual(next_batch(pool, {}, 2), pool[:2])
        self.assertEqual(next_batch(pool, {"0": 0, "1": 2}, 1)[0]["id"], "3")

    def test_local_specialization(self):
        s = ".macro pair\n    v_mov_b32 v0, 0\n    v_mov_b32 v1, 1\n.endm\npair\npair\n"
        src = specialize(
            s, "pair", {5: {2: "    v_mov_b32 v1, 1\n", 3: "    v_mov_b32 v0, 0\n"}}, ""
        )
        self.assertEqual([i.writes[0] for i in parse(src).code], ["v1", "v0", "v0", "v1"])
        with self.assertRaises(ValueError):
            specialize(s, "pair", {5: {6: "oops"}}, "")

    def test_guard(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            (path / "link").symlink_to(path)
            for v in ("asm/anything", "design/o", "hip/o", "S3_asm/anything", "S1_design/o", "S2_hip/o", "link/subdir"):
                with self.assertRaises(ValueError):
                    safe(path / v)

    def test_ds_alias_wait_and_semantic(self):
        src = """ds_load_b128 v[8:11], v1 offset:0
ds_load_b128 v[12:15], v2 offset:0
s_waitcnt lgkmcnt(0)
s_endpgm
"""

        def test(s, edges=()):
            p = parse(s)
            groups = [Group(str(i), (i,)) for i in range(len(p.code))]
            return certify(p, dependencies(p, edges), groups, [1, 0, *range(2, len(p.code))])

        self.assertEqual(test(src)["completion"][0]["full_wait"], [2])
        with self.assertRaises(ValueError):
            test(src, [Edge(0, 1, "Semantic", "fixed order", origin="test")])
        for bad in [
            src.replace("12:15", "8:11"),
            src.replace("lgkmcnt(0)", "lgkmcnt(1)"),
            src.replace("s_waitcnt", "s_barrier\ns_waitcnt"),
            src.replace("s_waitcnt", "s_cbranch_scc0 .Lskip\ns_waitcnt").replace(
                "s_endpgm", ".Lskip:\ns_endpgm"
            ),
        ]:
            with self.assertRaises(ValueError):
                test(bad)
