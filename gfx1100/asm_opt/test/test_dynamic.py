"""Independent CPU acceptance of state, heterogeneous DAG and feedback."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from asm_opt.analysis import dependencies
from asm_opt.core import ROOT, Edge, read, sha
from asm_opt.frontend import parse
from asm_opt.micro import hardware, portfolio, scheduling
from asm_opt.test import att_reference
from asm_opt.micro.offline import optimize
from asm_opt.micro.profile import Profile
from asm_opt.micro.proof import certify
from asm_opt.test.kernels.generate import generate
from asm_opt.test.test_micro import D0, D1, LG, M0, M1

PROFILE = ROOT.parent / "hw_prob/gpu_sim_prob/baseline"


class Dynamic(unittest.TestCase):
    def setUp(self):
        self.model = Profile(PROFILE)

    def test_fork_and_wait(self):
        code = parse("\n".join([D0, D1, "s_waitcnt lgkmcnt(1)", LG])).code
        s = att_reference.State()
        s.issue(code[0], self.model)
        other = s.fork()
        other.issue(code[1], self.model)
        self.assertEqual(len(s.pending["lgkm"]), 1)
        self.assertEqual(len(other.pending["lgkm"]), 2)
        a, b = other.pending["lgkm"]
        self.assertEqual(other.issue(code[2], self.model), a)
        self.assertEqual(other.issue(code[3], self.model), b)
        self.assertFalse(other.pending["lgkm"])
        self.assertNotIn("v44", s.ready)

    def test_backpressure_and_reuse(self):
        x, y = parse(M0 + "\n" + M1).code
        s = att_reference.State()
        s.issue(x, self.model)
        other = s.fork()
        s.issue(x, self.model)
        other.issue(y, self.model)
        self.assertEqual(s.matrix - other.matrix, self.model.q["accumulator_delay"])
        for _ in range(self.model.q["capacity"]):
            s.issue(y, self.model)
        self.assertGreater(s.stalls["queue"], 0)
        self.assertLessEqual(len(s.queue), self.model.q["capacity"])

    def test_valu_to_wmma_steady(self):
        # Two independent accumulator groups avoid charging accumulator reuse.
        for count, expected in ((0, 17), (1, 19), (4, 22), (8, 26), (16, 34)):
            with self.subTest(count=count):
                adds = [f"v_add_f32 v{64 + i}, v55, v56" for i in range(count)]
                code = parse("\n".join([M0, *adds, M1, *adds])).code
                result = att_reference.simulate(code, self.model, period=2, limit=30)
                self.assertTrue(result["converged"])
                self.assertEqual(result["interval"], expected)

    def test_valu_transition_and_idle(self):
        add, scalar, matrix = parse("v_add_f32 v57, v55, v56\ns_add_u32 s6, s7, s8\n" + M0).code
        idle = att_reference.State()
        idle.issue(add, self.model)
        busy = idle.fork()
        self.assertEqual(busy.signature(), idle.signature())
        # With one intervening scalar, ingress equals VALU end + transition.
        # A second scalar makes the queue idle.
        busy.issue(scalar, self.model)
        idle.issue(scalar, self.model)
        idle.issue(scalar, self.model)
        busy.issue(matrix, self.model)
        idle.issue(matrix, self.model)
        self.assertEqual(busy.matrix, busy.clock + self.model.q["ingress"] + self.model.service)
        self.assertEqual(idle.matrix - busy.matrix, 1 + self.model.q["idle_wmma"])

    def test_period_and_missing_coverage(self):
        code = parse(M0 + "\n" + M1).code
        # Saturation across many short iterations is different from cold dispatch.
        a = att_reference.simulate(code, self.model, period=2, limit=30)
        self.assertTrue(a["converged"])
        self.assertEqual(a["interval"], self.model.service)
        self.assertNotEqual(a["spans"][0], a["spans"][-1])
        b = att_reference.simulate(code, self.model, warmup=0, limit=3)
        self.assertFalse(b["converged"])
        c = att_reference.simulate(code, Profile(None))
        self.assertIsNone(c["interval"])
        self.assertEqual(c["coverage"], "unsupported")
        with self.assertRaises(ValueError):
            att_reference.simulate([], self.model)

    def test_measured_lookup_preserves_scope(self):
        m = self.model
        self.assertEqual(len(m.mixed), 38)
        pattern = "D" * 12 + "M" * 9
        self.assertEqual(m.lookup(pattern, 128)["iteration_interval"]["median"], 350)
        self.assertIsNone(m.lookup(pattern, 64))
        self.assertIsNone(m.lookup(pattern[::-1], 128))
        p = parse("\n".join([D0, D1] * 6 + [M0] * 9))
        w = list(range(21))
        d = dict(references=[dict(positions=w, threads=128)])

        def probe(seq):
            return hardware.evaluate(p, d, seq, {}, m, {})["windows"][0]

        self.assertTrue(probe(w)["reference"])
        self.assertIsNone(probe(w[:-2] + [20, 19])["reference"])

    def test_mixed_ready_set(self):
        lines = [
            "global_load_b128 v[52:55], v10, s[4:5]",
            D0,
            M0,
            "s_cmp_gt_u32 s19, 3",
            M1,
            LG,
            "s_barrier",
            D1,
            M1,
        ]
        p = parse("\n".join(lines))
        graph = dependencies(p, [Edge(2, 3, "Lifetime", "plugin", origin="sample")])
        ws = scheduling.windows(p, graph, range(len(lines)))
        self.assertEqual(ws, [[[0, 1, 2, 3, 4]], [[7, 8]]])

        def search(model):
            return list(scheduling.beam(p, graph, ws[0], model, 4, 4, 19))

        choices = search(self.model)
        self.assertEqual(choices, search(self.model))
        self.assertNotEqual(choices, search(Profile(None)))
        for _, seq in choices:
            self.assertLess(seq.index(2), seq.index(3))
            self.assertLess(seq.index(0), seq.index(1))
            self.assertLess(seq.index(2), seq.index(4))
            if list(seq) != list(range(5)):
                certify(p, graph, list(seq) + [5, 6, 7, 8], {}, set(range(len(lines))))

    def test_same_window_all_constraints(self):
        p = parse("\n".join([D0, M0, LG, D1, M1]))
        g = dependencies(p, [Edge(3, 4, "Lifetime", "only on second", origin="sample")])
        self.assertEqual(scheduling.predecessors(p, g, [[0, 1], [3, 4]]), [0, 1])

    def test_independent_clients(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            generate(root)
            for name, plugin in [
                ("vector_add", "generic"),
                ("lds_transpose", ROOT / "test/transpose_plugin.py"),
            ]:
                args = SimpleNamespace(
                    input=root / (name + ".s"),
                    out=root / name,
                    plugin=plugin,
                    profile=PROFILE,
                    width=6,
                    budget=80,
                    random_seed=11,
                )
                before = sha(args.input)
                self.assertGreater(optimize(args)["legal"], 0)
                self.assertEqual(sha(args.input), before)
                a = read(args.out / "archive.json")
                for v in a["legal"]:
                    self.assertEqual(sha(args.out / v["id"] / "kernel.s"), v["source_sha256"])
                with self.assertRaises(FileExistsError):
                    optimize(args)


class Feedback(unittest.TestCase):
    def test_archive_does_not_break_ties(self):
        a = dict(id="one", score=7)
        b = dict(a, projection={"windows": [{"reference": {"median": 1}}]})
        self.assertEqual(portfolio.rank(a, 2), portfolio.rank(b, 2))
        self.assertEqual(
            portfolio.finalists(
                [dict(id=i, interleaved=i == 2) for i in range(3)], {0: 2, 1: 1.9, 2: 1.2}, 2
            ),
            [0, 1],
        )

    def test_large_budget(self):
        pool = [
            dict(id=str(i), family="split_6" if i < 9 else "dag", score=2000 - i)
            for i in range(2000)
        ]
        cfg = dict(
            scheduler=dict(explore=0.2, patience=9),
            priority=["dag"],
            cover_all=["split_6"],
            seed=1,
            refine=True,
            batches=[128] * 8,
        )
        hist = {}
        calls = []
        for rnd, items, stop in portfolio.rounds(pool, hist, cfg, lambda h, n: calls.append(n)):
            if stop:
                self.assertEqual(stop, "budget")
                break
            if not rnd:
                self.assertEqual(sum(v["family"] == "split_6" for v in items), 9)
            for v in items:
                self.assertNotIn(v["id"], hist)
                hist[v["id"]] = 1 + rnd / 100
        self.assertEqual(len(hist), 1024)
        self.assertEqual(len(calls), 7)

    def test_inconclusive_leader_and_interleave(self):
        pool = [dict(id=i, interleaved=i == 2) for i in range(5)]
        self.assertEqual(portfolio.finalists(pool, {0: 1.2, 1: 1.1, 2: 1.01, 3: 0}, 3), [0, 1, 2])
        lose = dict(id=0, status="INCONCLUSIVE")

        def win(i, x, y):
            return dict(
                id=i,
                status="WIN",
                timings={"confirm": {"interval": [x]}, "replicate": {"interval": [y]}},
            )

        self.assertEqual(portfolio.winner([lose, win(2, 1.02, 1.04), win(1, 1.03, 1.03)])["id"], 1)
        self.assertIs(portfolio.winner([lose]), lose)


def test_split_names_follow_config_only():
    from asm_opt.micro.search import proposals

    p = parse("\n".join([D0, D1] * 3 + [M0] * 6))
    d = dict(regions=[[list(range(12))]], fill=[], wait=[], vm=[])
    cfg = dict(chunks=[2], width=1, wait_level=0)

    def names():
        return {family for family, _ in proposals(p, dependencies(p), d, cfg)}

    assert "split_2_036" not in names()
    cfg["priority"] = ["split_2_024"]
    assert "split_2_024" in names() and "split_2_036" not in names()


def test_non_matrix_clock_beam():
    from gpu_sim.profile import load

    p = parse("ds_load_b32 v2, v0\nv_add_f32 v4,v5,v6\nv_mul_f32 v7,v8,v9")
    graph = dependencies(p)
    blocks = scheduling.windows(p, graph, range(3), generic=True)
    proposals = list(
        scheduling.clock_proposals(p, graph, blocks, load(), "GL0", 42, width=6, random_paths=3)
    )
    assert proposals
    assert all(sorted(a["order"]) == [0, 1, 2] for _, actions in proposals for a in actions)
