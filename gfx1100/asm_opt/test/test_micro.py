"""Target-specific positive and negative cases without an operator plugin."""

import unittest

from asm_opt.analysis import dependencies
from asm_opt.frontend import parse
from asm_opt.micro.profile import Profile
from asm_opt.micro.proof import certify
from asm_opt.isa import FP16_WMMA as WM
from asm_opt.micro.search import batch, explore, interleaves, move, refine

D0 = "ds_load_b128 v[40:43], v50"
D1 = "ds_load_b128 v[44:47], v50"
LG = "s_waitcnt lgkmcnt(0)"
VM = "s_waitcnt vmcnt(0)"
M0 = WM + " v[16:23], v[0:7], v[8:15], v[16:23]"
M1 = WM + " v[24:31], v[0:7], v[8:15], v[24:31]"


def prove(lines, order=None, fixes=None, level=0):
    p = parse("\n".join(lines))
    ids = list(range(len(p.code)))
    return certify(p, dependencies(p), order or ids, fixes or {}, set(ids), level)


class Proof(unittest.TestCase):
    def test_matrix_families(self):
        from asm_opt.group.proof import certify as certify_group
        bf = M0.replace("_f16", "_bf16")
        for matrix in (M0, bf):
            p = parse("\n".join([matrix, D0, LG]))
            self.assertEqual(certify_group(p, dependencies(p), [], [1, 0, 2])["inversions"], 1)
            self.assertEqual(prove([matrix, D0, LG], [1, 0, 2])["inversions"], 1)
            self.assertEqual(prove([VM, matrix], [1, 0], level=1)["inversions"], 1)
        for lines in ([bf, D0, LG, M1], [bf.replace("_bf16", "_unknown"), D0, LG]):
            p = parse("\n".join(lines))
            with self.assertRaisesRegex(ValueError, "unsupported matrix family"):
                certify_group(p, dependencies(p), [], [1, 0, *range(2, len(lines))])
        with self.assertRaises(ValueError):
            prove([bf, D0.replace("40:43", "0:3"), LG], [1, 0, 2])

    def test_registers(self):
        self.assertEqual(prove([M0, M1], [1, 0])["inversions"], 1)
        for text in [M0, M1.replace("[0:7]", "[16:23]"), M1.replace("[24:31]", "[20:27]")]:
            with self.assertRaises(ValueError):
                prove([M0, text], [1, 0])
        with self.assertRaises(ValueError):
            prove([M0, M1], [1, 1])

    def test_ds(self):
        self.assertTrue(prove([D0, D1, LG], [1, 0, 2])["drains"])
        for tail in [
            "s_waitcnt lgkmcnt(1)",
            "s_barrier",
            "v_mov_b32 v5,v41",
            "s_cbranch_scc0 .exit\n" + LG + "\n.exit:\ns_endpgm",
        ]:
            lines = [D0, D1, tail]
            order = list(range(len(parse("\n".join(lines)).code)))
            order[:2] = [1, 0]
            with self.assertRaises(ValueError):
                prove(lines, order)

    def test_boundaries(self):
        for marker in ["s_barrier", "s_waitcnt vmcnt(1)", "s_nop 0", "s_branch .L\n.L:"]:
            with self.assertRaises(ValueError):
                prove([M0, marker, M1], [2, 1, 0], level=2)
        with self.assertRaises(ValueError):
            prove([M0, LG], [1, 0])
        self.assertTrue(prove([M0, LG], [1, 0], level=1))
        with self.assertRaises(ValueError):
            prove([D0, LG, M0.replace("[0:7]", "[40:47]")], [0, 2, 1], level=1)

    def test_prefetch_and_vm_independence(self):
        load = "global_load_b128 v[40:43], v50, s[4:5]"
        for op in ["v_mov_b32 v42, 0", "v_mov_b32 v50, 0", "v_mov_b32 v49, 1"]:
            with self.assertRaises(ValueError):
                prove([op, load], [1, 0])
        self.assertTrue(prove(["v_mov_b32 v49, 0", load], [1, 0]))
        self.assertTrue(prove([load, VM, M0], [0, 2, 1], level=1))
        for lines in [
            [load, VM, M0.replace("[0:7]", "[40:47]")],
            [load, M0, VM],
            [load, VM + " lgkmcnt(0)", M0],
        ]:
            with self.assertRaises(ValueError):
                prove(lines, [0, 2, 1], level=1)
        with self.assertRaises(ValueError):
            prove([load, VM, M0], [0, 2, 1])

    def test_isolated_wait(self):
        partial = "s_waitcnt vmcnt(3)"
        fixes = {0: VM, 2: partial}
        lines = [partial, D0, VM]
        self.assertEqual(prove(lines, fixes=fixes, level=2)["counters"][1]["prior_drain"], 0)
        for args in [
            (lines, None, fixes, 1),
            (lines, None, {2: partial}, 2),
            ([partial, "global_load_b128 v[40:43], v[0:1], off", VM], None, fixes, 2),
            ([partial, D0, ".alt:", VM], None, fixes, 2),
            (lines, [0, 2, 1], fixes, 2),
        ]:
            with self.assertRaises(ValueError):
                prove(*args)


class Search(unittest.TestCase):
    def test_vm_pair_uses_parent_threshold(self):
        for threshold in (1, 3):
            partial = f"s_waitcnt vmcnt({threshold})"
            p = parse("\n".join([partial, D0, VM]))
            domain = dict(allowed=[0, 1, 2], regions=[], fill=[], wait=[], vm=[[0, 2]])
            cfg = dict(proposal_limit=4, wait_level=2, families=[], width=4)
            result = explore(p, dependencies(p), domain, Profile(None), cfg, lambda *_: True)
            self.assertEqual(result["rejected"], [])
            self.assertEqual(
                [r["fixes"] for r in result["legal"]], [{"0": VM}, {"0": VM, "2": partial}]
            )

    def test_interleave(self):
        self.assertEqual(
            interleaves(list(range(12)), list(range(12, 21)), 4, [0, 3, 6]),
            [0, 1, 2, 3, 12, 13, 14, 4, 5, 6, 7, 15, 16, 17, 8, 9, 10, 11, 18, 19, 20],
        )
        with self.assertRaises(ValueError):
            interleaves([1, 2], [3], 1, [1, 0])

    def test_advisor(self):
        class Stub:
            def propose(self, ctx):
                return [
                    {},
                    *[
                        dict(hypothesis="test", evidence="test", falsify="test", actions=[act])
                        for act in [
                            dict(op="erase"),
                            move([0, 1], [1, 0]),
                            dict(op="swap", source=1, target=9),
                        ]
                    ],
                ]

        p = parse(M0 + "\n" + M1)
        d = dict(allowed=[0, 1], regions=[], fill=[], wait=[], vm=[])
        c = dict(proposal_limit=10, wait_level=0, families=[], width=4)

        def run(advisor=None):
            return explore(
                p, dependencies(p), d, Profile(None), c, lambda order, fixes: True, advisor
            )

        self.assertFalse(run()["legal"])
        r = run(Stub())
        self.assertEqual(len(r["rejected"]), 3)
        self.assertEqual(len(r["legal"]), 1)
        self.assertEqual(r["legal"][0]["model"][0]["coverage"], "unsupported")

    def test_exploration(self):
        pool = [
            dict(id=i, family=f, score=i * 10000, actions=[], order=order, fixes={})
            for i, (f, order) in enumerate(
                [("a", [1, 0, 2, 3]), ("a", [1, 3, 2, 0]), ("b", [0, 1, 3, 2])]
            )
        ]
        self.assertEqual([v["id"] for v in batch(pool, {}, 2, 1, ["a", "b"])], [0, 2])
        self.assertEqual(next(refine(pool, {0: 1.1, 2: 1}, 2))[0], "combine")
        self.assertEqual(batch(pool, {0: 1.1, 2: 1}, 2, 1, []), [pool[1]])


def test_dynamic_interleave_is_not_a_family_label():
    from asm_opt.micro.scheduling import interleaved_windows
    p = parse("\n".join([D0, D1, M0, M1, LG]))
    assert interleaved_windows(p, [0,1,2,3]) == []
    assert interleaved_windows(p, [0,2,1,3]) == ["DMDM"]
    assert interleaved_windows(p, [0,2,4,1,3]) == []
