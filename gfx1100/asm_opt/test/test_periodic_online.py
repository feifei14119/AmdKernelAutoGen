"""Hardware admission policy for a stand-alone scheduler pass."""
import pytest

from asm_opt.contract import ScheduleContract
from asm_opt.depctr import MODE2, DRAIN
from asm_opt.frontend import parse
from asm_opt.online import schedule, rechecks
from asm_opt.test.test_online_engine import limits
from asm_opt.test.test_online_space import TestBinding as Binding
from gpu_sim.profile import load


@pytest.mark.parametrize("waves", [1, 3, 8, 16])
def test_non_matrix_order_replay_and_history(waves):
    p = parse("\n".join([MODE2, "v_add_f32 v3, v1, v2", "v_mul_f32 v4, v3, v1",
                         "v_mul_f32 v8, v6, v2", "v_add_f32 v9, v8, v1",
                         "v_add_f32 v7, v1, v2", DRAIN, "s_endpgm"]))
    ids = tuple(range(1,6))
    contract = ScheduleContract(frozenset(ids), (ids,), (), (),
                                (dict(period=1, positions=list(ids)+[6]),))
    cfg = dict(periodic_seeds=4, wait_level=1, strategy="full", elite=2,
               position_attempts=64, position_share=.25, position_parents=2,
               search_mode="standard", search_limits={}, detail=0)
    sp = Binding()
    sp.bind(p, contract, load(), cfg, "unrelated", waves=waves)
    rows, stats = sp.generate([], 0, 6, 42, 64)
    assert 1 <= len(rows) <= 4
    assert stats["periodic"]["selected"] == [r["id"] for r in rows]
    baseline = stats["periodic"]["paths"][0]["baseline"]
    assert baseline["waves"] == waves and baseline["scope"] == "heuristic"
    assert ("shared_simd_proxy" in baseline["limitations"]) == (waves > sp.model["simds_per_wgp"])
    assert baseline["peak_occupancy"][-1]["va_vdst"] > 0
    assert stats["fast"] <= 64
    history = []
    for i, row in enumerate(rows):
        order = row["order"]
        assert order.index(1) < order.index(2) and order.index(3) < order.index(4)
        _, proof = sp.prove(row)
        history.append(dict(row, cycles=10+i, gain=.03, cost=1., proof=proof,
                            confirmed=True, advance=i == 0))
    later, evidence = sp.generate(history, 1, 6, 43, 64)
    assert "periodic" not in evidence and evidence["parents"]
    assert not set(stats["periodic"]["selected"]).intersection(r["id"] for r in later)


def test_seeds_charge_budget_without_consuming_race_or_stopping_empty_design():
    cfg = limits(periodic_seeds=5, max_gpu=10, max_fast=50, first_round_fast=12)
    records = []
    for s in ["x", "y"]:
        task, _ = schedule(cfg, ["x", "y"], records, 0)
        assert task == (s, [], 0, 5, 12)
        records.append(dict(symbol=s, round=0, rows=[] if s=="x" else [{}]*5,
                            stats=dict(fast=10), gain=0, rate=1))
    task, _ = schedule(cfg, ["x","y"], records, 0)
    assert task[2] == 1 and task[3] <= 3
    assert rechecks([{}]*6, [], cfg, 0) == list(range(1,6))


def test_equal_cost_ties_use_distinct_legal_orders_even_without_a_target():
    ids = tuple(range(1, 6))
    p = parse("\n".join([MODE2] + [f"v_add_f32 v{i+2}, v1, v2" for i in ids]
                        + [DRAIN, "s_endpgm"]))
    contract = ScheduleContract(frozenset(ids), (ids,), (), (),
                                (dict(period=1, positions=list(ids)),))
    sp = Binding()
    sp.bind(p, contract, load(), dict(wait_level=1, periodic_seeds=4), "x", waves=3)
    rows, stats = sp.generate([], 0, 4, 123, 8)
    assert len({sp.prove(row)[0].source for row in rows}) == 4
    assert stats["fast"] <= 8
    assert stats["periodic"]["timing"] is None
    short, stats = sp.generate([], 0, 4, 123, 1)
    assert len(short) == stats["fast"] == 1


def test_periodic_confirmation_receipt_rejects_duplicates_and_changed_cycles():
    from types import SimpleNamespace
    from asm_opt.online import evaluate, Evaluator
    from asm_opt.preschedule.warm_start import review

    cfg = dict(periodic_seeds=4, top=1, screen=1, confirm=1, parent_epsilon=.01)
    def row(key, code):
        return dict(id=key, plain_sha256=code, origin="periodic", prediction=None)

    def generate(*args):
        rows = [row("a", "orig"), row("b", "one"), row("c", "two"), row("d", "three")]
        log = dict(selected=[r["id"] for r in rows], requested=4, steps=2,
                   paths=[dict(target_ii=3)])
        return rows, dict(fast=4, pool=4, periodic=log)

    seen = []
    def measure(rows, seed, reps, blocks):
        return [[dict(p50=8 if r["id"] == "d" else 10)] * blocks for r in rows]

    space = SimpleNamespace(cfg=cfg, generate=generate, symbol="x", base=row("base", "orig"))
    evaluator = Evaluator(build=iter, validate=lambda r: seen.append(r["id"]),
                          measure=measure, rate=lambda r,c: 10/c,
                          admissible=lambda parent, trial: True)
    result = evaluate(space, [], 4, 0, 4, evaluator, 10)
    assert seen == ["b", "c", "d"]
    assert review([result], cfg) == [dict(symbol="x", pool=4, selected=4, measured=3,
                                          best=4, baseline=5, target=3, advanced=1)]
    result["rows"][0]["cycles"] += 1
    with pytest.raises(ValueError):
        review([result], cfg)
    result["rows"][0]["cycles"] -= 1
    result["rows"][0]["plain_sha256"] = "orig"
    with pytest.raises(ValueError):
        review([result], cfg)


def test_explicit_limit_counts_standalone_pass():
    cfg = limits(periodic_seeds=4, max_rounds=1)
    row = dict(symbol="x", round=0, stats=dict(fast=2), rows=[{}])
    assert schedule(cfg, ["x"], [row], 0) == (None, "rounds")
    cfg["max_rounds"] = 2
    assert schedule(cfg, ["x"], [row], 0)[0][2] == 1


def test_unstable_and_shared_model_cannot_rank_seeds():
    from types import SimpleNamespace
    from math import isinf
    from asm_opt.preschedule.warm_start import _estimate

    space = SimpleNamespace(launch_waves=2, model=dict(simds_per_wgp=3))
    row = dict(prediction=8, model_assessment=dict(converged=True, advisory_rank=True,
                                                  coverage="heuristic"))
    assert _estimate(space, row) == 8
    space.launch_waves = 5
    assert isinf(_estimate(space, row))
    space.launch_waves = 1
    row["model_assessment"]["converged"] = False
    assert isinf(_estimate(space, row))


def test_replayed_control_cannot_respend_a_measured_source_slot():
    from asm_opt.core import digest
    p = parse("\n".join([MODE2, "v_add_f32 v3, v1, v2", "v_mul_f32 v5, v6, v7",
                         "v_add_f32 v8, v3, v2", DRAIN, "s_endpgm"]))
    ids = (1, 2, 3)
    contract = ScheduleContract(frozenset(ids), (ids,), (), (),
                                (dict(period=1, positions=list(ids)),))
    sp = Binding()
    cfg = dict(periodic_seeds=3, wait_level=1, strategy="full", elite=2, detail=0,
               search_mode="standard", search_limits={}, static_proposals=True)
    sp.bind(p, contract, load(), cfg, "other", waves=2)
    order = sp.ids.copy()
    order[1:3] = [2, 1]
    child, _ = sp.prove(dict(family="permutation", order=order))
    sp.controls["different_recipe"] = child, {}, sp.loops
    first, _ = sp.generate([], 1, 5, 32, 32)
    assert any(r["family"] == "different_recipe" for r in first)
    history = [dict(id="measured", source_sha256=digest(child.source.encode()))]
    second, stats = sp.generate(history, 1, 5, 32, 32)
    assert stats["source_duplicates"] == 1
    assert all(r["family"] != "different_recipe" for r in second)


def test_partial_release_keeps_low_drain_alternative_within_budget(monkeypatch):
    from types import SimpleNamespace as NS
    from asm_opt.preschedule import warm_start

    # Two different scores and the same opcode shape. The lower-drain
    # candidate must compete even when its full-wait parent ranked poorly.
    def empty(*args):
        return iter(())

    monkeypatch.setattr(warm_start, "_layouts", lambda *args: iter([("noop", [0])]))
    monkeypatch.setattr(warm_start, "_estimate", lambda space, row: row["prediction"])
    sp = NS(cfg=dict(wait_level=2, release_share=.4), ids=[0], periods=1,
            symbol="unit", base=dict(id="base"), program=NS(source="input"),
            controls={}, domain=NS(inversions=lambda **kw: iter(())), transforms=NS(), has_exits=True, launch_waves=1,
            model=dict(simds_per_wgp=4), prove=lambda row: None, retimed=empty,
            ladders=empty, partial=empty, partial_vm=empty, periodic_controls=empty,
            anchors=lambda order: iter(range(6)))
    def witnessed(order, parent):
        if parent == "asm":
            return
        key = str(parent)
        x = NS(op="s_waitcnt_depctr", text=DRAIN if parent < 5 else DRAIN.replace("(0)", "(1)"))
        sp.controls[key] = (NS(code=[x], source=key),)
        yield key
    sp.witnessed = witnessed
    sp.spec = lambda family, order, parent: dict(id=family, family=family, prediction=int(family))
    rows, stats = warm_start.prepare(sp, 2, 6)
    assert stats["fast"] == 6
    assert [r["id"] for r in rows] == ["0", "5"]
