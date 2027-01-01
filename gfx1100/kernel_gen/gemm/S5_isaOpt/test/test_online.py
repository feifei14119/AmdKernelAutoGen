import unittest
from pathlib import Path
from asm_opt.online import schedule
from S5_isaOpt.online import configuration, decide, selection

HERE = Path(__file__).resolve().parents[1]


class Online(unittest.TestCase):
    def test_all_presets(self):
        for f in (HERE / "config").glob("*.json"):
            cfg = configuration(f, 12)
            self.assertEqual(cfg["policy"]["primary"], "core_sclk")
            self.assertEqual(
                cfg["policy"]["max_confirmations"], 12 * 2 * (1 + cfg["top"])
            )

    def test_depctr_budget(self):
        config = HERE / "config/default.json"
        for v in (-1, 1.1, "1", True):
            with self.assertRaises(ValueError):
                configuration(config, 1, {"depctr_share": v})
            with self.assertRaises(ValueError):
                configuration(config, 1, {"release_share": v})
        for v in (0, 0.1, 1):
            self.assertEqual(configuration(config, 1, {"depctr_share": v})["depctr_share"], v)

    def test_two_confirmations_and_aa(self):
        cfg = configuration(HERE / "config/default.json", 12)

        def row(i):
            return dict(
                id=i,
                m=576,
                n=768,
                k=640,
                symbol="test",
                clock=2482,
                design=100,
                latency_us=1 if i == 0 else 100,
            )

        rows = [row(i) for i in [0, 0, 1]]

        def panel(values):
            samples = [[dict(p50=v)] * cfg["blocks"] for v in values]
            aa, trials, stable = decide(rows, samples, cfg)
            return dict(samples=samples, aa=aa, trials=trials, stable=stable)

        win = panel([19000, 19000, 16000])
        self.assertEqual(selection(rows, [win, win])["winner"], 1)
        for fail in (
            [19000, 19000, 19500],
            [19000, 19000, 18900],
            [19000, 16000, 14000],
        ):
            self.assertEqual(selection(rows, [win, panel(fail)])["winner"], 0)

    def test_coverage_and_budget(self):
        keys = list("abc")
        cfg = configuration(HERE / "config/default.json", 3, dict(max_gpu=3))
        records = []
        for k in keys:
            task, stop = schedule(cfg, keys, records, 0)
            s, hist, rnd, n, fast = task
            self.assertEqual((s, hist, rnd, n), (k, [], 0, 1))
            records.append(
                dict(symbol=s, stats=dict(fast=1), rows=[{}], gain=0, rate=1)
            )
        self.assertEqual(schedule(cfg, keys, records, 0), (None, "budget"))
        self.assertEqual(schedule(cfg, keys, records, 1e9), (None, "time"))

    def test_noisy_screen_can_only_nominate(self):
        cfg = configuration(HERE / "config/smoke.json", 12)
        self.assertEqual(cfg["policy"]["max_confirmations"], 48)
        obs = [[dict(p50=100)] * cfg["blocks"]] * 2 + [[dict(p50=99)] * cfg["blocks"]]
        aa, candidates, stable = decide([{}, {}, {"id": 1}], obs, cfg)
        self.assertTrue(stable)
        self.assertIn("baseline_sclk", aa)
        self.assertNotIn("baseline_us", candidates[0]["comparison"])
        with self.assertRaisesRegex(ValueError, "incomplete pairs"):
            decide([{}, {}, {"id": 1}], [x[:-1] for x in obs], cfg)

    def test_reference_requires_pairwise_win(self):
        from asm_opt.online import nominees, freeze_panel

        cfg = configuration(HERE / "config/smoke.json", 2)
        pilot = [[dict(p50=100)] * 8, [dict(p50=v) for v in [95, 105] * 4]]
        frozen = freeze_panel(cfg, pilot)
        assert frozen["blocks"] == 32 and cfg["blocks"] == 16

        def row(i):
            return dict(
                id=i,
                origin="reference" if i == 1 else "candidate",
                gain=0.1 * i,
                confirmed=True,
                m=96,
                n=96,
                k=320,
                symbol="x",
                clock=2400,
                design=90,
            )

        rows = [row(0), row(0), *nominees([row(2), row(1)], cfg)]

        def outcome(t):
            samples = [[dict(p50=x)] * 16 for x in (100, 100, 90, t)]
            aa, trials, stable = decide(rows, samples, cfg)
            return dict(samples=samples, aa=aa, trials=trials, stable=stable)

        assert selection(rows, [outcome(89.9), outcome(87)])["winner"] == 1
        assert selection(rows, [outcome(87), outcome(88)])["winner"] == 2

    def test_invalid_clock_window_retries_the_whole_block_only(self):
        from S5_isaOpt.online import measure, OversizedWindow

        class Fake:
            def __init__(self, error):
                self.error = error
                self.calls = []

            def sample(self, row, reps, seed, offset, raw):
                self.calls.append((row, seed, offset))
                if len(self.calls) == 2:
                    raise self.error
                return dict(p50=len(self.calls))

        fake = Fake(OversizedWindow(227771))
        panel = measure(fake, [0, 1], 99, 1, 1)
        self.assertEqual(fake.calls[:2], fake.calls[2:])
        self.assertEqual(sorted(x[0]["p50"] for x in panel), [3, 4])
        self.assertTrue(all(len(x[0]["discarded"]) == 1 for x in panel))
        with self.assertRaisesRegex(ValueError, "coverage"):
            measure(Fake(ValueError("coverage")), [0, 1], 99, 1, 1)


def test_parent_improvement_is_not_promotion():
    from S5_isaOpt.online import advances

    def sample(t):
        return [dict(p50=t)] * 3

    rows = [
        dict(confirmed=True, gain=0.003, confirm=sample(997)),
        dict(confirmed=True, gain=0.002, confirm=sample(998)),
        dict(confirmed=False),
    ]
    assert [a for _, _, a in advances(rows, sample(1000), 0.0005)] == [True, False]
    assert not any(a for _, _, a in advances(rows, sample(997), 0.0005))
    assert not any(a for _, _, a in advances(rows, sample(1000), 0.01))
    for bad in [
        dict(position_parents=0),
        dict(parent_epsilon=-0.1),
        dict(position_share=1.01),
        dict(position_attempts=True),
    ]:
        with __import__("pytest").raises(ValueError):
            configuration(HERE / "config/default.json", 1, bad)


def test_joint_parent_coverage():
    from asm_opt.micro.lineages import joint_priority

    def proposal(parent, score):
        return dict(parent=parent, family="sample_a", prediction=score, action={})

    slow_prediction = proposal("elite", 150)
    base = proposal("base", 100)
    split = dict(proposal("edit", 99), action=dict(layout_parent="elite"))
    def best(chosen):
        return min([slow_prediction,base],key=lambda r:joint_priority(r,chosen,"sample_","base"))
    assert best([])==slow_prediction
    assert best([slow_prediction])==base
    assert best([split])==base


def test_dispatch_window_requires_independent_envelope():
    from asm_opt_plugin.core_worker import valid_window

    assert valid_window(201000, 90000)
    assert not valid_window(201000, 49000)
    assert not valid_window(3100, 250000)
    assert not valid_window(1 << 19, 200000)
    assert not valid_window(0, 1200)
    assert not valid_window(1, True)


def test_composition_round_robin_and_previous_lineages():
    from asm_opt.micro.lineages import joint_priority, parent_streams

    def edits(seq, name):
        yield name
        if name == "bad":
            raise ValueError("blocked")
        yield name + "2"

    rejected = []
    sources = [([i], name, i) for i, name in enumerate(("a", "bad", "c"))]
    assert list(parent_streams(edits, sources, rejected)) == [
        ("a", [0], 0), ("bad", [1], 1), ("c", [2], 2),
        ("a2", [0], 0), ("c2", [2], 2),
    ]
    assert rejected == ["blocked"]
    a = dict(parent="a", family="combined", action={}, prediction=100)
    b = dict(a, parent="b", prediction=120)
    parent = dict(a, parent="alias", action=dict(layout_parent="a"))
    assert min([a, b], key=lambda r: joint_priority(r, [], "combined", "base", [parent])) == b
    assert min([a, b], key=lambda r: joint_priority(r, [b], "combined", "base", [parent])) == a


def test_recheck_preserves_first_sweep_and_independent_limits():
    from asm_opt.online import rechecks
    config = HERE / "config/default.json"
    cfg = configuration(config, 44, {"recheck_after_first": True})
    normal = configuration(config, 44)
    assert cfg["policy"] == normal["policy"]
    rows = [dict(origin="model") for _ in range(13)]
    samples = [[dict(p50=i + 1)] * 2 for i in range(len(rows))]
    assert rechecks(rows, samples, cfg, 0) == rechecks(rows, samples, normal, 1) == [1, 2, 3]
    assert rechecks(rows, samples, cfg, 1) == list(range(1, len(rows)))
    assert rechecks(rows[:1], samples[:1], cfg, 2) == []
    with unittest.TestCase().assertRaises(ValueError):
        configuration(config, 44, {"recheck_after_first": 1})
