"""Instruction-level synchronization moves must be proven independently of search."""

import unittest

from asm_opt.analysis import dependencies
from asm_opt.frontend import parse
from asm_opt.micro.proof import certify
from asm_opt.micro.sync import proposals
from asm_opt.reorder import edit
from asm_opt.test.test_micro import D0, LG, M0, VM

BAR = "s_barrier"


def proof(lines, order, scopes=None, level=1):
    p = parse("\n".join(lines))
    ids = list(range(len(p.code)))
    return certify(
        p,
        dependencies(p),
        order,
        {},
        set(ids),
        level,
        [ids] if scopes is None else scopes,
    )


class Sync(unittest.TestCase):
    def test_generate_and_verify(self):
        p = parse("\n".join([M0, LG, BAR, M0]))
        graph = dependencies(p)
        ids = list(range(4))
        found = set()
        for family, actions in proposals(p, graph, [ids], ids, 2):
            order, fixes = edit(4, actions, "L2", [])
            result = certify(p, graph, order, fixes, set(ids), 1, [ids])
            found.add((family, tuple(order)))
            self.assertTrue(result["crossings"])
        self.assertIn(("cross_wait", (1, 0, 2, 3)), found)
        self.assertIn(("cross_barrier", (1, 2, 0, 3)), found)
        self.assertIn(("cross_barrier", (0, 1, 3, 2)), found)

    def test_independent(self):
        for fence, inst in [
            (VM, D0),
            (BAR, "s_cmp_gt_u32 s1, 1"),
            (LG, M0),
            (VM, M0),
            (BAR, "v_add_nc_u32 v3, v4, v5"),
        ]:
            for pair in ([fence, inst], [inst, fence]):
                self.assertEqual(len(proof(pair, [1, 0])["crossings"]), 1)

    def test_unsafe(self):
        for lines in (
            [BAR, D0],
            [BAR, LG],
            [VM, LG],
            [LG, D0],
            [BAR, "ds_store_b128 v50, v[40:43]"],
            [BAR, "global_load_b128 v[40:43], v50, s[4:5]"],
            [BAR, "s_mov_b32 exec_lo, 1"],
            [BAR, "s_nop 0"],
            [VM + " lgkmcnt(0)", M0],
            [M0, ".tail:", BAR],
        ):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                proof(lines, [1, 0])
        for scopes in ([], [[0], [1]], [[0]], [[0, 1], [1]]):
            with self.assertRaises(ValueError):
                proof([BAR, M0], [1, 0], scopes)
        with self.assertRaises(ValueError):
            proof([BAR, M0], [1, 0], level=0)
        with self.assertRaises(ValueError):
            proof([".loop:", M0, "s_cbranch_scc1 .loop", BAR], [2, 1, 0])

    def test_use_before_completion(self):
        uses_d0 = M0.replace("[0:7]", "[40:47]")
        with self.assertRaisesRegex(ValueError, "pending"):
            proof([D0, LG, BAR, uses_d0], [0, 3, 1, 2])
        with self.assertRaisesRegex(ValueError, "pending"):
            proof(["global_load_b128 v[40:43], v50, s[4:5]", VM, uses_d0], [0, 2, 1])
        with self.assertRaisesRegex(ValueError, "pending"):
            proof([".loop:", LG, uses_d0, D0, "s_branch .loop"], [1, 0, 2, 3])


def test_ordered_hoist():
    from asm_opt.micro.hoist import hoists

    lines = [D0, VM, "s_cmp_eq_u32 s7, 0", "s_cselect_b32 s3, 1, 0", "s_lshl_b32 s5, s3, 6", M0]
    p = parse("\n".join(lines))
    ids = list(range(len(lines)))
    families = set()
    for name, actions in hoists(p, dependencies(p), [ids], ids):
        order, _ = edit(len(ids), actions, "L2", [])
        proof(lines, order)
        assert order.index(2) < order.index(3) < order.index(4)
        families.add(name)
    assert families == {"hoist_matrix", "hoist_scalar", "spread_scalar"}
    assert not list(hoists(p, dependencies(p), [ids[:2], ids[2:]], ids))


def test_preserve_interior_controls():
    p = parse("\n".join([D0, D0.replace("40:43", "44:47"), M0]))
    from asm_opt.micro.hoist import hoists

    ids = list(range(3))
    rows = dict(hoists(p, dependencies(p), [ids], ids))
    assert rows["hoist_matrix_inside_ds_R_run1_one"][0]["order"] == [2, 1]


def test_focus_expands_compute_widths():
    from asm_opt.micro.hoist import neighbors

    p = parse("\n".join([D0, VM, M0, M0, M0, M0]))
    ids = list(range(6))
    anchor = [dict(op="schedule_region", region=[1, 2], order=[2, 1])]
    rows = list(neighbors(p, dependencies(p), [ids], ids, anchor))
    assert len(rows) == 8
    for _, actions in rows:
        order, fix = edit(6, actions, "L2", [])
        certify(p, dependencies(p), order, fix, set(ids), 1, [ids])


def test_scoped_isa_classes():
    from asm_opt.micro.scheduling import interleaved_windows

    store = "ds_store_b64 v50, v[40:41]"
    matrix = M0.replace("_f16", "_bf16")
    p = parse("\n".join([store, matrix, store]))
    assert interleaved_windows(p, range(3)) == ["WMW"]
    proof([store, store, matrix], [0, 2, 1])
    proof(["ds_load_b32 v40, v50", "ds_load_b64 v[42:43], v50", LG], [1, 0, 2])
    proof(["v_add_f32 v4, v1, v2", "s_mov_b32 s3, 7"], [1, 0])
    for x in [
        "s_nop 0",
        "s_mov_b32 exec_lo, 0",
        "ds_store_b32 v2, v4",
        "global_load_b64 v[0:1], v3, s[4:5]",
    ]:
        with __import__("pytest").raises(ValueError):
            proof([BAR, x], [1, 0])
