from asm_opt.online import race


def test_promotion_uses_only_completed_rounds():
    by = {str(i): [dict(rate=i, gain=0)] * 2 for i in range(8)}
    by["3"][-1] = dict(rate=3, gain=1)
    assert race(by, 1, 2) == set(by)
    selected = race(by, 2, 2)
    assert selected == {"3", "5", "6", "7"}
    by["7"].append(dict(rate=0, gain=0))
    assert race(by, 2, 2) == selected
    assert race(by, 2, 0) == set(by)
    for i in ("3", "5", "6"):
        by[i].append(dict(rate=int(i), gain=0))
    assert len(race(by, 3, 2)) == 3
    assert not race(by, 4, 2)


def test_panel_retains_absolute_and_incumbent_leaders_without_extra_trials():
    from asm_opt.online import nominees

    def row(i, cycles, gain, advance=False):
        return dict(id=i, cycles=cycles, gain=gain, advance=advance,
                    confirmed=True, origin="search")
    history = [row(1, 105, .06), row(2, 104, .05), row(3, 103, .04),
               row(4, 90, .02), row(5, 92, .01, True),
               dict(row(6, 70, .12), confirmed=False)]
    cfg = dict(strategy="full", top=3)
    assert [r["id"] for r in nominees(history, cfg)] == [1, 2, 3]
    assert [r["id"] for r in nominees(history, dict(cfg, panel_diversity=True))] == [1, 4, 5]


def test_adaptive_tail_requires_paired_progress_and_respects_caps():
    from asm_opt.online import schedule

    cfg = dict(max_fast=30, max_gpu=20, max_seconds=60, adaptive_tail=True,
               batches=[4], patience=1, search_epsilon=.01)
    record = dict(symbol="s", rows=[dict(advance=True, increment=.03)],
                  rate=1, gain=.03, stats=dict(fast=3))
    assert schedule(cfg, ["s"], [record], 3)[0][2] == 1
    assert schedule(cfg, ["s"], [record], 60) == (None, "time")
    assert schedule(dict(cfg, max_gpu=1), ["s"], [record], 3) == (None, "budget")
    assert schedule(dict(cfg, adaptive_tail=False), ["s"], [record], 3)[0] is None
    for row in [dict(advance=False), dict(advance=True, increment=.001)]:
        assert schedule(cfg, ["s"], [record, dict(record, rows=[row])], 5)[0] is None


def test_protection_is_absolute_frozen_and_finite():
    from asm_opt.online import schedule, leaders

    keys = list("abcdefghi")
    def sample(s, rate, gain=0):
        return dict(symbol=s, rows=[dict(advance=False)], rate=rate, gain=gain, stats=dict(fast=1))
    by = {s: [sample(s, 30-i, 1 if i >= 4 else 0) for _ in range(2)]
          for i, s in enumerate(keys)}
    protected = leaders(by, 2, 2, 2)
    assert protected == set("ab")
    assert len(race(by, 2, 2, protected)) == 5
    assert protected <= race(by, 2, 2, protected)
    assert not leaders(by, 1, 2, 2)
    assert not leaders(by, 2, 0, 2)
    by["a"].append(sample("a", 0))
    assert leaders(by, 2, 2, 2) == protected

    cfg = dict(max_fast=100, max_gpu=100, max_seconds=60, adaptive_tail=True,
               batches=[3, 2, 2], patience=2, search_epsilon=.01, race_after=2,
               protected_leaders=2)
    records = [sample(s, 30-i) for _ in range(2) for i, s in enumerate(keys)]
    assert schedule(dict(cfg, protected_leaders=0), keys, records, 2)[0] is None
    assert schedule(dict(cfg, equal_budget=True), keys, records, 2)[0] is None
    assert schedule(cfg, keys, records, 60) == (None, "time")
    assert schedule(dict(cfg, max_gpu=len(records)), keys, records, 2) == (None, "budget")
    for s in "ab":
        task, stop = schedule(cfg, keys, records, 2)
        assert task[0] == s and task[2] == 2
        records.append(sample(s, 0))
    assert schedule(cfg, keys, records, 2)[0] is None
    for d in records:
        d["rows"] = []
    assert schedule(cfg, keys, records[:-2], 2)[0] is None


def test_tail_needs_sustained_rate_not_only_noisy_promotions():
    from asm_opt.online import tail_progress

    def check(rates):
        rows = [dict(rate=v, rows=[dict(advance=True, increment=.05)]) for v in rates]
        return tail_progress(rows, 3, 3, .01)

    assert check([100, 101, 99])
    assert check([100, 101, 99, 98, 102])
    assert not check([100, 101, 99, 98, 100, 110])
    assert check([100, 101, 99, 102, 100, 103])
    assert not check([100, 101, 99, 102, 100, 103, 102, 102, 120])
    assert check([100, 101, 99, 102, 100, 103, 104, 105, 90])


def test_feedback_clock_is_independent_of_first_pass_and_resume():
    from asm_opt.online import budget_elapsed, schedule
    from S5_isaOpt.online import configuration
    from S5_isaOpt.test.test_prefetch import PRESET
    import json
    import pytest
    cfg = configuration(PRESET, 1)
    job = dict(elapsed=2100, feedback_start=2100)
    record = dict(symbol="x", rows=[dict(advance=False)], rate=8, gain=0, stats=dict(fast=1))
    assert schedule(cfg, ["x"], [record], budget_elapsed(cfg, job))[0][2] == 1
    resumed = json.loads(json.dumps(job))
    resumed["elapsed"] += cfg["max_seconds"]
    assert schedule(cfg, ["x"], [record], budget_elapsed(cfg, resumed)) == (None, "time")
    explicit = configuration(PRESET, 1, {"max_seconds": 1000})
    assert schedule(explicit, ["x"], [record], budget_elapsed(explicit, job)) == (None, "time")
    assert schedule(dict(cfg, max_gpu=1), ["x"], [record], 0) == (None, "budget")
    with pytest.raises(ValueError, match="feedback clock"):
        budget_elapsed(cfg, dict(elapsed=3, feedback_start=4))


def test_fresh_peak_defaults_and_overrides():
    from types import SimpleNamespace
    from workflow.online import search_config
    from S1_design.fresh_design import fresh_options
    args = SimpleNamespace(mode="fresh", isa_config=None, preset=None)
    for raw in ([], ["--mode=peek-perf"], ["--mode","peek-perf","--portfolio"]):
        assert search_config(args, fresh_options(raw)).name == "online_joint.json"
    assert search_config(args, ["128", "128", "128"]).name == "default.json"
    assert search_config(args, fresh_options(["--mode","peek-perf","--trials","5"])).name == "default.json"
    args.preset = "quick"
    assert search_config(args, fresh_options([])).name == "quick.json"
    args.preset, args.isa_config = None, "explicit.json"
    assert search_config(args, fresh_options([])) == "explicit.json"


def test_plateau_requires_paired_stagnation_and_small_headroom():
    from asm_opt.online import plateau, schedule
    assessment = dict(model_floor=100, converged=True, advisory_rank=True, coverage="heuristic")
    parent = dict(id="p", advance=True, prediction=102, model_assessment=assessment)
    stats = dict(fast=1, model_scope=dict(shared_simd_proxy=False))
    first = dict(symbol="s", rows=[parent], stats=stats, rate=1, gain=.1)
    stalled = dict(first, rows=[dict(advance=False)], gain=0, incumbent="p",
                   incumbent_confirm=[dict(p50=x) for x in (102, 103, 104)])
    series = [first] + [stalled] * 4
    assert plateau(series, 2, .001, .05)
    assert not plateau(series[:-1], 2, .001, .05)
    for change in (dict(incumbent="q"), dict(gain=.01), dict(rows=[parent]),
                   dict(incumbent_confirm=[dict(p50=99)]),
                   dict(incumbent_confirm=[dict(p50=108)])):
        assert not plateau(series[:-1] + [dict(stalled, **change)], 2, .001, .05)
    cfg = dict(max_fast=100, max_gpu=100, max_seconds=60, protected_leaders=1,
               race_after=2, batches=[4]*8, patience=2, search_epsilon=.001)
    assert schedule(cfg, ["s"], series, 1)[0] is not None
    assert schedule(dict(cfg, plateau_tolerance=.05), ["s"], series, 1)[0] is None
