import itertools
import tempfile
import unittest
from pathlib import Path

from asm_opt.analysis import dependencies
from asm_opt.comparison import compare
from asm_opt.core import ROOT, Edge, Group, guard, new, read, save
from asm_opt.frontend import integer, parse
from asm_opt.models import NullModel, SteadyModel
from asm_opt.plugin import Generic, contract, load
from asm_opt.reorder import edit, verify
from asm_opt.scheduler import schedules
from asm_opt.search import search
from asm_opt.test.kernels.generate import MUL, generate
from asm_opt.trace import decode

SAMPLE = """v_mov_b32 v1, 1
v_mov_b32 v2, 2
v_add_nc_u32 v3, v1, v2
v_mov_b32 v4, 4
"""


class Engine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.p = parse(SAMPLE)
        self.g = Generic()
        self.policy = read(ROOT / "test/policy.json")

    def legal(self, text, order):
        p = parse(text)
        return verify(p, dependencies(p), order, self.g.groups(p), "L2")

    def test_expansion(self):
        text = """.set base, 8
.macro pair x
    .irp i,0,1
    .if \\i < 1
    v_mov_b32 v[base+\\x+\\i], 7
    .else
    v_mov_b32 v[base+\\x+\\i], 8
    .endif
    .endr
.endm
pair 2
pair 4
.rept 2
    s_nop 0
.endr
"""
        p = parse(text)
        self.assertEqual([x.writes for x in p.code[:4]], [("v10",), ("v11",), ("v12",), ("v13",)])
        self.assertNotEqual(p.code[0].stack, p.code[2].stack)
        self.assertEqual(p.render(list(range(6))), text)
        q = parse(p.render([1, 0, 2, 3, 4, 5]))
        self.assertEqual(q.code[0].writes, ("v11",))
        self.assertEqual(q.code[2].writes, ("v12",))

    def test_invalid_input(self):
        for text in ['.include "x"', ".macro x\ns_endpgm", "v_mov_b32 v[8:2], 1", ""]:
            with self.assertRaises(ValueError):
                parse(text)
        with self.assertRaises(ValueError):
            integer('open("x")')

    def test_registers(self):
        p = parse("s_addc_u32 s4,s0,s1\ns_cbranch_scc0 .L\n.L:\ns_endpgm")
        self.assertIn("scc", p.code[0].writes)
        self.assertIn("scc", p.code[1].reads)
        self.assertEqual(dependencies(p)["successors"][1], [2])
        p = parse("ds_load_b128 v[4:7], v3\nv_mov_b32 v9,v7")
        self.assertIn("v7", p.code[0].writes)
        self.assertIn("exec", p.code[0].reads)

    def test_loop_edges(self):
        p = parse(".L:\nv_add_nc_u32 v2,v1,v0\nv_mov_b32 v1,v3\ns_cbranch_scc0 .L\ns_endpgm")
        graph = dependencies(p)
        self.assertIn(Edge(1, 0, "RAW", "v1", 1), graph["edges"])
        self.assertIn(Edge(0, 1, "WAR", "v1"), graph["edges"])
        self.assertIn("v1", graph["live"][0])
        self.assertRaises(ValueError, dependencies, parse("s_branch missing"))

    def test_async(self):
        p = parse(
            "global_load_b32 v1,v0,s[0:1]\nds_load_b32 v2,v0\ns_waitcnt vmcnt(0)\ns_waitcnt lgkmcnt(0)\ns_barrier"
        )
        w = dependencies(p)["waits"]
        self.assertEqual(w[2]["possible"], [0, 1])
        self.assertEqual(w[3]["possible"], [1])
        self.assertEqual(w[4]["possible"], [])

    def test_exhaustive(self):
        valid = set()
        for permutation in itertools.permutations(range(4)):
            try:
                self.legal(SAMPLE, list(permutation))
                valid.add(permutation)
            except ValueError:
                pass
        expected = {
            o for o in itertools.permutations(range(4)) if o.index(2) > max(o.index(0), o.index(1))
        }
        self.assertEqual(valid, expected)
        generated = schedules(
            self.p, dependencies(self.p), self.g.groups(self.p), list(range(4)), "L2", 32
        )
        self.assertEqual(valid, {tuple(o) for _, o in generated})

    def test_blocked(self):
        for a, b in [
            ("v_mov_b32 v1,v2", "v_mov_b32 v2,v3"),
            ("v_mov_b32 v1,v2", "v_mov_b32 v1,v3"),
            ("v_mov_b32 v1,v2", "v_mov_b32 v3,v1"),
            ("ds_load_b128 v[4:7],v0", "v_mov_b32 v3,v6"),
            ("ds_load_b32 v4,v0", "ds_load_b32 v1,v3"),
            ("s_mov_b32 exec_lo,s3", "v_mov_b32 v3,v2"),
            ("s_barrier", "v_mov_b32 v0,v3"),
            ("unknown x", "v_mov_b32 v0,v3"),
            ("s_waitcnt vmcnt(0)", "v_mov_b32 v2,v3"),
        ]:
            with self.subTest(a=a, b=b), self.assertRaises(ValueError):
                self.legal(a + "\n" + b, [1, 0])

    def test_matrix_hazard(self):
        text = MUL + "v_mov_b32 v1,v2\nv_mov_b32 v16,0"
        self.assertRaises(ValueError, self.legal, text, [0, 2, 1])
        self.assertRaises(ValueError, self.legal, text, [2, 1, 0])

    def test_moves_and_rollback(self):
        groups = [Group("a", (0, 1)), Group("b", (2, 3))]
        actions = [
            {"op": "split_group", "group": "a", "sizes": [1, 1]},
            {"op": "interleave", "source": "a", "target": "b", "before_indices": [0, 1]},
        ]
        order, _ = edit(4, actions, "L2", groups)
        self.assertEqual(order, [0, 2, 1, 3])
        self.assertRaises(ValueError, edit, 4, actions, "L1", groups)
        self.assertRaises(ValueError, edit, 4, [{"op": "remove", "id": 1}], "L2", groups)
        self.assertEqual(edit(4, [], "L1", groups)[0], list(range(4)))
        self.assertRaises(
            ValueError, verify, self.p, dependencies(self.p), [1, 0, 2, 3], groups, "L1"
        )
        self.assertRaises(
            ValueError, verify, self.p, dependencies(self.p), [0, 0, 2, 3], groups, "L2"
        )

    def test_wait_fix(self):
        p = parse("global_load_b32 v1,v0,s[0:1]\ns_waitcnt vmcnt(1)")
        self.assertTrue(
            verify(p, dependencies(p), [0, 1], self.g.groups(p), "L2", {1: "s_waitcnt vmcnt(0)"})
        )
        for bad in ["s_waitcnt vmcnt(2)", "s_waitcnt lgkmcnt(0)", "s_barrier"]:
            self.assertRaises(
                ValueError, verify, p, dependencies(p), [0, 1], self.g.groups(p), "L2", {1: bad}
            )

    def test_plugins(self):
        generate(self.dir)
        p = parse((self.dir / "lds_transpose.s").read_text())
        plug, _ = load(ROOT / "test/transpose_plugin.py")
        groups, edges = contract(plug, p)
        self.assertTrue(any(len(g.ids) > 1 for g in groups))
        self.assertEqual(edges[0].kind, "Lifetime")
        self.assertRaises(ValueError, contract, plug, self.p)
        self.assertRaises(ValueError, dependencies, p, [Edge(3, 2, "BAD", "backward")])

    def test_advisor(self):
        class Bad:
            def propose(self, ctx):
                return [
                    {},
                    {
                        "hypothesis": "bad",
                        "evidence": "x",
                        "falsify": "y",
                        "actions": [{"op": "bypass"}],
                    },
                ]

        config = {"level": "L2", "budget": 4, "seed": 42, "width": 2}
        result = search(
            self.p, dependencies(self.p), self.g.groups(self.p), self.g, NullModel(), config, Bad()
        )
        self.assertGreaterEqual(len(result["rejected"]), 2)
        self.assertTrue(result["selected"])
        self.assertEqual(
            result,
            search(
                self.p,
                dependencies(self.p),
                self.g.groups(self.p),
                self.g,
                NullModel(),
                config,
                Bad(),
            ),
        )

    def test_profile(self):
        profile = self.dir / "profile.json"
        save(
            profile,
            {
                "parameters": {
                    "wmma_f32_16x16x16_f16": {
                        "identified": True,
                        "bare": 10,
                        "mixed_overhead": 1,
                        "valu_service": 1,
                    }
                }
            },
        )
        model = SteadyModel(profile)
        self.assertEqual(model.predict(parse(MUL + "v_add_f32 v1,v3,v4\n" + MUL).code).interval, 12)
        self.assertEqual(
            model.predict(parse(MUL + "v_add_f32 v1,v16,v4\n" + MUL).code).coverage, "partial"
        )
        self.assertIsNone(model.predict(self.p.code).interval)

    def test_statistics(self):
        for b, expected in [(0.8, "WIN"), (1, "INCONCLUSIVE"), (1.4, "LOSS")]:
            self.assertEqual(compare([[1, b]] * 16, self.policy)["verdict"], expected)
        self.assertRaises(ValueError, compare, [[1, 1]], self.policy)
        self.assertRaises(ValueError, compare, [[1, 0]] * 16, self.policy)
        self.assertRaises(ValueError, compare, [[1, float("nan")]] * 16, self.policy)

    def test_isolation(self):
        (self.dir / "link").symlink_to(self.dir)
        self.assertRaises(ValueError, new, self.dir / "link" / "sub")
        self.assertRaises(ValueError, new, self.dir / "asm" / "sub")
        self.assertRaises(FileExistsError, new, self.dir)
        with self.assertRaises(ValueError), guard([self.dir]):
            (self.dir / "cache").touch()

    def test_att_filter(self):
        save(self.dir / "code.json", {"code": [["v_mov_b32", 0, 1, "", 1, 1024]]})
        for i in range(2):
            save(
                self.dir / f"se0_wv{i}.json",
                {"num_stitched": i, "num_insts": 1, "wave": {"instructions": [[1, 2, 3, 4, 1]]}},
            )
        result = decode(self.dir)
        self.assertEqual(result["complete"], 1)
        self.assertEqual(result["waves"][0]["events"][0]["issue"], 4)
        self.assertEqual(decode(self.dir, [])["complete"], 0)


if __name__ == "__main__":
    unittest.main()
