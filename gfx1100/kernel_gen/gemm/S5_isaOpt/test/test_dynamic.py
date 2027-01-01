"""Live parent fixtures selected explicitly, with no dependency on an old run ID."""

import os
import unittest
from S5_isaOpt.test.historical import Historical, legacy_config
from pathlib import Path

from asm_opt.analysis import dependencies
from asm_opt.core import read, require
from asm_opt.frontend import parse
from asm_opt.micro import hardware, portfolio
from asm_opt.micro.profile import Profile
from asm_opt.micro.search import explore
from asm_opt.plugin import load
from workflow.handoff import baselines
from S5_isaOpt.optimize import HERE, PROFILE, ROOT


def delayed(source):
    """Only rewrite the normal path of the known, two-fragment step macro."""
    head, sep, tail = source.partition(".macro step ")
    body, end, rest = tail.partition(".endm")
    compute = "    compute_k16 v_frag1\n"
    release = "    s_barrier\n" + compute
    publish = "    s_barrier\n    read_k16 v_frag0, 0\n"
    require(
        sep
        and end
        and body.count(release) == body.count(publish) == 1
        and body.count(compute) == 2
        and body.index(release) < body.index(publish),
        "unsupported single-slot step",
    )
    body = body.replace(release, "    s_barrier\n").replace(
        publish, "    s_barrier\n" + compute + "    read_k16 v_frag0, 0\n"
    )
    return head + sep + body + end + rest


class Config(unittest.TestCase):
    def test_budgets(self):
        for file in (HERE / "config").glob("*.json"):
            cfg = read(file)
            portfolio.validate(cfg, 4)
            from asm_opt.micro.neighborhood import Limits
            limits = Limits.preset(cfg["search_mode"], **cfg["search_limits"])
            self.assertGreaterEqual(limits.steady, sum(cfg["batches"]))
            self.assertFalse({"anchors", "chunks"} & cfg.keys())
            self.assertFalse(cfg["priority"] or cfg["cover_all"] or cfg["families"])
            cfg["policy"]["max_confirmations"] = 31
            with self.assertRaisesRegex(ValueError, "budget"):
                portfolio.validate(cfg, 4)
            from asm_opt.micro.neighborhood import Limits
            limits = Limits.preset(cfg["search_mode"], **cfg["search_limits"])
            self.assertGreaterEqual(limits.steady, sum(cfg["batches"]))
            self.assertFalse({"anchors", "chunks"} & cfg.keys())
            self.assertFalse(cfg["priority"] or cfg["cover_all"] or cfg["families"])


@unittest.skipUnless(os.getenv("GEMM_TEST_ASM"), "set GEMM_TEST_ASM to the verified plan")
class DynamicParents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = {}
        plan = Path(os.environ["GEMM_TEST_ASM"])
        folder = ROOT / "S3_asm/kernels"
        cls.model = Profile(PROFILE)
        cls.config = legacy_config(read(HERE / "config/default.json"))
        for row in baselines(plan):
            p = parse((folder / row["source"]).read_text())
            ctx, _ = load(ROOT / "asm_opt_plugin/l2")
            ctx.identify(p, dict(parent=row, plan=plan))
            graph = dependencies(p, ctx.constraints(p))
            cls.items[row["slots"]] = (ctx, p, graph, Historical(ctx).domain(graph))

    def test_shared_search_without_templates(self):
        from S3_asm.static_search import StaticPaths
        from S3_asm.lower import flat_program
        from asm_opt.micro.neighborhood import Limits
        from asm_opt.reorder import edit
        from asm_opt_plugin.static_search import portfolio as generate

        ctx, p, _, _ = self.items[2]
        flat = flat_program(p, ctx.base.source.with_suffix(".flat.s").read_text())
        graph = dependencies(flat, ctx.constraints(flat))
        live = ctx.domain(graph)
        offline = StaticPaths(ctx.m, ctx.ids)
        self.assertEqual(set(live), {"allowed", "sync_scopes", "loops", "operation_groups"})
        self.assertEqual(set(live["allowed"]), offline.allowed)
        self.assertEqual(live["loops"], offline.loops())
        self.assertEqual(live["sync_scopes"], offline.sync_scopes())
        self.assertEqual(live["operation_groups"], offline.operation_groups())
        limits = Limits.preset("smoke", structural_hints=False, detail=4)
        def sample(level, allowed, scopes, loops):
            return list(generate(flat, graph, allowed, 23, self.model.device, "GL2", scopes,
                                 loops, limits, ctx.base, (), level))
        rows = sample(1, offline.allowed, offline.sync_scopes(), offline.loops())
        self.assertTrue(rows)
        self.assertEqual(rows, sample(2, set(live["allowed"]), live["sync_scopes"], live["loops"]))
        for family, actions, _ in rows:
            self.assertFalse(family.startswith(("interleave_", "cross_", "hoist_", "split_")))
            order, fixes = edit(len(flat.code), actions, "L2", [])
            ctx.check(order, fixes)

    def test_unrolled_windows(self):
        self.assertEqual(set(self.items), {1, 2, 3, 4})
        for slots, (ctx, p, graph, d) in self.items.items():
            self.assertEqual(len(d["loops"]), 2 if slots == 3 else 1)
            for loop in d["loops"]:
                idx = loop["positions"]
                self.assertEqual(
                    sum(p.code[i].kind == "wmma" for i in idx), ctx.m.period * ctx.m.slices * 9
                )
                self.assertTrue(
                    all(j in graph["successors"][i] for i, j in zip(idx, idx[1:] + idx[:1]))
                )
            self.assertTrue(d["mixed"])
            self.assertTrue(all(set(w) <= set(d["allowed"]) for ws in d["mixed"] for w in ws))
            # The measured four-slot layout requires A then B then WMMA.
            # A live L1 winner may have put B first or split the two reads.
            matches = [w for ws in d["regions"] for w in ws if slots == 4
                       and [ctx.meta[i]["tag"] for i in w] == ["read_A"] * 6 + ["read_B"] * 6 + ["acc"] * 9
                       and "offset:12288" in p.code[w[0]].text]
            self.assertEqual([r["positions"] for r in d["references"]], matches)

    def test_all_cuts_and_coverage(self):
        for slots, (ctx, p, g, d) in self.items.items():
            cfg = self.config | dict(
                families=["split_6", "split_4_036", "output_order", "first_use"]
            )
            a = explore(p, g, d, self.model, cfg, ctx.check)
            self.assertTrue(a["legal"])
            if slots == 1 and not ctx.m.clamped:
                self.assertFalse(any(x["interleaved"] for x in a["legal"]))
                continue
            pool = portfolio.select(a["legal"], {}, cfg["batches"][0], cfg, 0)
            cuts = [v for v in pool if v["family"] == "split_6"]
            self.assertEqual(len(cuts), 9)
            self.assertTrue(all(v["projection"]["paths"] for v in pool))
            if d["references"]:
                self.assertTrue(all(v["projection"]["windows"][0]["reference"] for v in cuts))
                self.assertTrue(
                    any(not v["projection"]["windows"][0]["same_operands"] for v in pool)
                )

    def test_control_and_wait(self):
        ctx, p, g, d = self.items[4]
        baseline = list(range(len(p.code)))
        branch = next(i for i in d["loops"][0]["positions"] if p.code[i].op.startswith("s_cbranch"))
        self.assertFalse(any(branch in w for ws in d["mixed"] for w in ws))
        invalid = baseline.copy()
        invalid[branch], invalid[branch + 1] = invalid[branch + 1], invalid[branch]
        with self.assertRaises((KeyError, ValueError)):
            from asm_opt.micro.proof import certify
            certify(p, g, invalid, {}, set(d["allowed"]), 1, d["sync_scopes"])
        x = hardware.evaluate(p, d, baseline, {}, self.model, self.config["scheduler"])
        if d["references"]:
            self.assertEqual(x["windows"][0]["reference"]["median"], 350)
        else:
            self.assertEqual(x["windows"], [])

    def test_scoped_sync(self):
        for slots, (ctx, p, graph, d) in self.items.items():
            cfg = self.config | dict(families=["cross_barrier", "cross_wait"])
            pool = explore(p, graph, d, self.model, cfg, ctx.check)
            if ctx.m.clamped:
                self.assertIn("cross_barrier", {v["family"] for v in pool["legal"]})
            for row in pool["legal"]:
                self.assertTrue(row["proof"]["crossings"])
                for event in row["proof"]["crossings"]:
                    a, b = event["instruction"], event["fence"]
                    self.assertEqual(ctx.meta[a]["phase"], "coreloop")
                    self.assertEqual(ctx.meta[a]["step"], ctx.meta[b]["step"])
                    self.assertTrue(any({a, b} <= set(w) for w in d["sync_scopes"]))

    def test_prefetch_scope(self):
        for slots, (ctx, p, graph, d) in self.items.items():
            cfg = self.config | dict(families=["prefetch_init", "prefetch_zero", "vm_overlap"])
            pool = explore(p, graph, d, self.model, cfg, ctx.check)
            self.assertEqual(pool["rejected"], [])
            expected = {"prefetch_init", "prefetch_zero"}
            if slots == 4 and ctx.m.clamped:
                expected.add("vm_overlap")
            self.assertEqual({x["family"] for x in pool["legal"]}, expected)
            for v in pool["legal"]:
                new = v["order"]
                old = list(range(len(new)))
                loads = [i for i in old if p.code[i].op == "global_load_b128"]
                self.assertEqual([i for i in new if i in loads], loads)
                if v["family"] == "vm_overlap":
                    self.assertTrue(v["proof"]["crossings"])
                    self.assertTrue(all(ctx.meta[i]["phase"] == "coreloop" for i in old if i != new[i]))
                    continue
                self.assertLess(new.index(loads[0]), loads[0])
                self.assertFalse(v["fixes"])
                self.assertTrue(all(ctx.meta[i]["phase"] == "prologue" for i in old if i != new[i]))

    def test_single_slot_publication_depends_on_asm(self):
        from asm_opt_plugin.mapping import Mapping
        from asm_opt_plugin.strategies import generate

        ctx, p, _, _ = self.items[1]

        def proposals(m):
            _, rows, rejected = generate(m, dependencies(m.p, m.extra), 16)
            return (
                any(x["pattern"] == "read_A1.0 read_B1.0 acc0.1" for x in rows),
                any("single slot" in x["reason"] for x in rejected),
            )

        if ctx.m.clamped:
            # The read-before-C1 schedule is now already the baseline.
            self.assertEqual(proposals(ctx.m), (False, False))
            source = ctx.m.p.source.replace(
                "    read_k16 v_frag0, 0\n    compute_k16 v_frag1",
                "    read_k16 v_frag0, 0",
            ).replace("    // Six younger", "    compute_k16 v_frag1\n    // Six younger")
            self.assertEqual(proposals(Mapping(parse(source), ctx.base)), (False, True))
            return
        self.assertEqual(proposals(ctx.m), (False, True))
        alternative = delayed(p.source)
        self.assertEqual(proposals(Mapping(parse(alternative), ctx.base)), (True, False))
        with self.assertRaises(ValueError):
            delayed(alternative)


def test_mixed_parent_suborders():
    from asm_opt_plugin.l2.plugin import reorder_kind
    from asm_opt.micro.proof import DS
    from asm_opt.isa import FP16_WMMA as WM
    p = parse("\n".join([f"{WM} v[16:23], v[0:7], v[8:15], v[16:23]",
                         "ds_load_b128 v[40:43], v50",
                         f"{WM} v[24:31], v[0:7], v[8:15], v[24:31]",
                         "ds_load_b128 v[44:47], v50"]))
    assert reorder_kind(p,range(4),WM,[1,0])["order"] == [2,1,0,3]
    assert reorder_kind(p,range(4),DS,[1,0])["order"] == [0,3,2,1]
