"""Online feedback tests without a device, operator import or workload shape."""

import pytest

from asm_opt.online import optimize


def limits(**extra):
    return dict(dict(max_fast=80, max_gpu=16, max_seconds=120, batches=[3, 2, 1],
                     patience=3, search_epsilon=.01), **extra)


def run_round(task):
    symbol, past, rnd, n, fast = task
    assert len(past) == sum([3, 2, 1][:rnd])
    return dict(symbol=symbol, rows=[{} for _ in range(n)], round=rnd, gain=.05,
                stats=dict(fast=min(fast, 2*n)), rate=1+rnd)


def test_feedback_checkpoint_resumes_pending_work_and_preserves_coverage():
    records = []
    def checkpoint(name, result, start):
        assert name == f"round-{len(records):05}.json"
        assert result["sequence"] == len(records)
        assert result not in records

    cfg = limits()
    assert optimize(cfg, ["x", "y"], records, lambda: 200, run_round, checkpoint) == "time"
    assert [(r["symbol"], r["round"]) for r in records] == [("x", 0), ("y", 0)]
    assert optimize(cfg, ["x", "y"], records, lambda: 1, run_round, checkpoint) == "rounds"
    assert [(r["symbol"], r["round"]) for r in records[2:]] == [
        ("x", 1), ("y", 1), ("x", 2), ("y", 2),
    ]


@pytest.mark.parametrize("invalid", [dict(symbol="z"), dict(round=1),
                                    dict(rows=[{}]*4), dict(stats=dict(fast=81))])
def test_reject_wrong_or_oversized_round_before_commit(invalid):
    records = []
    with pytest.raises(ValueError, match="task|budget"):
        optimize(limits(), ["x"], records, lambda: 0, lambda t: run_round(t) | invalid,
                 lambda *args: pytest.fail("invalid receipt committed"))
    assert not records


def test_evaluate_verifies_only_distinct_code_and_uses_external_rates():
    from types import SimpleNamespace
    from asm_opt.online import Evaluator, evaluate

    def row(key, code):
        return dict(id=key, plain_sha256=code, origin="search", prediction=None)

    cfg = dict(top=1, screen=1, confirm=1, parent_epsilon=.01)
    base = row("base", "orig")
    seen = []
    def generate(*args):
        return [row("a", "orig"), row("b", "new"), row("c", "new")], dict(fast=4)

    def measure(rows, seed, reps, blocks):
        assert seen == ["b"]
        return [[dict(p50=8 if r["id"] == "b" else 10)] * blocks for r in rows]

    space = SimpleNamespace(base=base, symbol="s", cfg=cfg, generate=generate)
    evaluator = Evaluator(build=iter, validate=lambda r: seen.append(r["id"]),
                          measure=measure, rate=lambda r, c: 48/c,
                          admissible=lambda parent, trial: False)
    result = evaluate(space, [], 3, 0, 4, evaluator, 0)
    assert result["stats"]["binary_duplicates"] == 2
    assert result["rate"] == 6
    assert result["rows"][0]["confirmed"] and not result["rows"][0]["advance"]
    with pytest.raises(ValueError, match="proposal over budget"):
        evaluate(space, [], 2, 0, 4, evaluator, 0)


def test_panel_rejects_single_or_different_controls():
    from asm_opt.confirmation import select

    with pytest.raises(ValueError, match="independent panels"):
        select([dict(id=0)]*2, [{}], None)
    with pytest.raises(ValueError, match="independent panels"):
        select([dict(id=0), dict(id=1)], [{}, {}], None)


def test_balanced_clock_respects_only_declared_retry_exception():
    from asm_opt.confirmation import measure
    from types import SimpleNamespace

    calls = []
    def sample(row, reps, seed, offset, raw):
        calls.append((row, seed, offset))
        if len(calls) == 2:
            raise TimeoutError(100)
        return dict(p50=2)

    clock = SimpleNamespace(sample=sample)
    with pytest.raises(TimeoutError):
        measure(clock, [0, 1], 123, 1, 2)
    calls.clear()
    samples = measure(clock, [0, 1], 123, 1, 2, invalid_window=TimeoutError)
    assert calls[:2] == calls[2:4]
    assert calls[2][0] == calls[5][0]
    assert samples[0][0]["discarded"] == samples[1][0]["discarded"]


def test_online_policy_accepts_non_cycle_measurements_and_explicit_edit_defaults():
    from asm_opt.online_policy import configuration

    policy = dict(method="paired_sign_v1", pair_order="balanced_random",
                  direction="lower", family_alpha=.05, min_speedup_ratio=1.01,
                  regression_ratio_floor=.99, seed=19)
    config = dict(seed=1, search_mode="standard", search_limits={}, wait_level=1,
                  scheduler=dict(elite=3, top_k=2, patience=2), batches=[2, 1],
                  policy=policy)
    kwargs = dict(edits={"optional_edit": False}, primary="latency_us")
    cfg = configuration(config, 2, **kwargs)
    assert cfg["policy"]["primary"] == "latency_us"
    assert not cfg["optional_edit"]
    with pytest.raises(ValueError, match="exploration"):
        configuration(config, 2, {"optional_edit": "enabled"}, **kwargs)


def test_plateau_requires_scoped_converged_evidence_for_retirement():
    from asm_opt.online import plateau

    assessment = dict(model_floor=100, converged=True, advisory_rank=True, coverage="heuristic")
    parent = dict(id="p", advance=True, prediction=101, model_assessment=assessment)
    stats = dict(model_scope=dict(shared_simd_proxy=False))
    first = dict(rows=[parent], stats=stats, gain=.1)
    stalled = dict(rows=[{}], stats=stats, gain=0, incumbent="p",
                   incumbent_confirm=[dict(p50=101)])

    def retire(start=first, end=stalled):
        return plateau([start, stalled, end], 1, .001, .05)

    assert retire()
    for scope in ({}, dict(shared_simd_proxy=True)):
        bad = dict(model_scope=scope)
        assert not retire(start=dict(first, stats=bad))
        assert not retire(end=dict(stalled, stats=bad))
    for bad in (dict(converged=False), dict(advisory_rank=False), dict(unknown=True),
                dict(coverage="partial"), dict(model_floor=float("nan"))):
        row = dict(parent, model_assessment={**assessment, **bad})
        assert not retire(start=dict(first, rows=[row]))
    for sample in ({}, dict(p50=float("nan")), dict(p50=float("inf"))):
        assert not retire(end=dict(stalled, incumbent_confirm=[sample]))
