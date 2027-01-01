"""Exercise the actual online generator without client packages or a GPU."""

import pytest
from asm_opt.contract import ScheduleContract
from asm_opt.frontend import parse
from asm_opt.micro.online_space import OnlineSpace
from asm_opt.depctr import MODE2, DRAIN
from gpu_sim.profile import load


class TestBinding(OnlineSpace):
    periods = 1

    @staticmethod
    def readback(original, source, order):
        trial = parse(source)
        assert [i.text for i in trial.code] == [original.code[i].text for i in order]
        return trial

    def prove_semantics(self, order, *, refill):
        assert not refill
        self.state.verify_permutation(order)
        return order

    def portfolio(self, seed, limits):
        return ()


@pytest.mark.parametrize("waves", [1, 4, 7, 16])
def test_online_budget_without_external_proof_adapter(waves):
    code = [MODE2, "v_add_f32 v3, v1, v2", "v_mul_f32 v5, v6, v7",
            "v_add_f32 v8, v3, v2", "v_mul_f32 v9, v10, v11", DRAIN, "s_endpgm"]
    p = parse("\n".join(code))
    contract = ScheduleContract(
        frozenset(range(1, 5)), ((1, 2, 3, 4),), (), (),
        (dict(period=1, positions=list(range(1, 6))),),
    )
    cfg = dict(wait_level=2, strategy="full", elite=2, depctr_share=.1,
               release_share=.4, position_attempts=64, position_share=.25,
               position_parents=3, detail=0, search_mode="standard", search_limits={})
    space = TestBinding()
    space.bind(p, contract, load(), cfg, "trial", waves=waves)
    rows, stats = space.generate([], 0, 8, 41, 128)
    assert 0 < len(rows) <= 8
    assert stats["fast"] <= 128 and stats["model_scope"]["promotion"] == 0
    assert stats["model_scope"]["waves"] == waves
    assert stats["model_scope"]["shared_simd_proxy"] == (waves > 4)
    assert stats["positions"]
    for row in rows:
        assert row["order"].index(1) < row["order"].index(3)
        space.prove(row)
    history = []
    for i, row in enumerate(rows):
        _, proof = space.prove(row)
        history.append(dict(row, cycles=90 + i, gain=.05, cost=1., proof=proof,
                            confirmed=True, advance=i == 0))
    next_rows, stats = space.generate(history, 1, 8, 42, 128)
    assert stats["parents"] and stats["fast"] <= 128
    assert not ({r["id"] for r in rows} & {r["id"] for r in next_rows})
    for row in next_rows:
        space.prove(row)


def test_sim_screening_has_no_client_or_geometry_dependency():
    from asm_opt.test.test_screening import POLICY
    p = parse("\n".join([MODE2, "v_add_f32 v3, v1, v2", "v_mul_f32 v5, v6, v7",
                        "v_add_f32 v8, v3, v2", "v_mul_f32 v9, v10, v11", DRAIN, "s_endpgm"]))
    contract = ScheduleContract(frozenset(range(1, 5)), ((1, 2, 3, 4),), (), (),
                                (dict(period=1, positions=list(range(1, 6))),))
    cfg = dict(wait_level=2, strategy="full", elite=2, depctr_share=.1,
               release_share=.4, position_attempts=64, position_share=.25,
               position_parents=3, detail=0, search_mode="standard", search_limits={},
               sim_filter=dict(POLICY, walk=.1))
    sp = TestBinding()
    sp.bind(p, contract, load(), cfg, "trial", waves=2)
    rows, stats = sp.generate([], 0, 5, 41, 64)
    assert 0 < len(rows) <= 5 and stats["fast"] <= 64
    assert stats["screening"]["best"] > 0
    for row in rows:
        assert row["model_assessment"]["issue_floor"] == 0
        sp.prove(row)


def test_cpu_walk_after_short_source(monkeypatch):
    from asm_opt.test.test_screening import POLICY
    code = [MODE2] + [f"v_add_f32 v{i}, v1, v2" for i in range(3, 12)] + [DRAIN, "s_endpgm"]
    ids = tuple(range(1, 10))
    contract = ScheduleContract(frozenset(ids), (ids,), (), (),
                                (dict(period=1, positions=list(ids)),))
    cfg = dict(wait_level=2, strategy="full", elite=2, depctr_share=0,
               release_share=0, position_attempts=64, position_share=.25,
               position_parents=3, detail=0, search_mode="standard", search_limits={},
               sim_filter=dict(POLICY, walk=.03))
    sp = TestBinding()
    sp.bind(parse("\n".join(code)), contract, load(), cfg, "trial", waves=2)
    original = sp.spec
    calls = []
    def score(*args):
        row = original(*args)
        row["prediction"] = 1 if not calls else 3
        calls.append(row["id"])
        return row
    monkeypatch.setattr(sp, "spec", score)
    _, stats = sp.generate([], 0, 8, 41, 4096)
    assert stats["fast"] < 2048 and stats["cpu_seeds"] > 0
    assert 0 < stats["cpu_walk"] <= int(.03 * 4096)


def test_fixed_trace_feedback_stays_in_budget():
    ids = tuple(range(1, 6))
    program = parse("\n".join([MODE2] + [f"v_add_f32 v{i}, v1, v2" for i in range(3, 8)]
                              + [DRAIN, "s_endpgm"]))
    contract = ScheduleContract(frozenset(ids), (ids,), (), (),
                                (dict(period=1, positions=list(ids)),))
    cfg = dict(wait_level=2, strategy="full", elite=2, depctr_share=0,
               release_share=0, position_attempts=64, position_share=.25,
               position_parents=3, detail=0, search_mode="standard", search_limits={},
               trace_policy=dict(share=.25, proposals=10))
    sp = TestBinding()
    sp.bind(program, contract, load(), cfg, "trial", waves=1)
    sp.trace_feedback = dict(parent=sp.base["id"], order=sp.ids, receipt="trace",
                             hot={2: (None, 1)},
                             hints=[dict(producer=2, consumer=4, priority=10)])
    rows, stats = sp.generate([], 0, 8, 41, 128)
    assert stats["fast"] <= 128 and len(rows) <= 8 and stats["trace"]["selected"]
    from asm_opt.micro.feedback import quality
    assert stats["weight"] == quality([])["weight"]
    for row in rows:
        sp.prove(row)

    # Rejected control continuations must leave the ordinary search live.
    attempts = []
    sp.trace_feedback.update(control=dict(family="test"), scale=.5)
    sp.continue_control = lambda parent, seq: attempts.append(seq)
    rows, stats = sp.generate([], 0, 8, 41, 128)
    assert 0 < len(attempts) <= 2 and rows and not stats["trace"]["proposed"]
    assert all(r["action"]["mechanism"] != "trace_move" for r in rows)


def test_combined_trace_competes_inside_existing_quota(monkeypatch):
    ids = tuple(range(1, 9))
    program = parse("\n".join([MODE2] + [f"v_add_f32 v{i}, v1, v2" for i in range(3, 11)]
                              + [DRAIN, "s_endpgm"]))
    contract = ScheduleContract(frozenset(ids), (ids,), (), (),
                                (dict(period=1, positions=list(ids)),))
    cfg = dict(wait_level=2, strategy="full", elite=2, depctr_share=0,
               release_share=0, position_attempts=64, position_share=.25,
               position_parents=3, detail=0, search_mode="standard", search_limits={},
               trace_policy=dict(share=.25, proposals=10))
    sp = TestBinding()
    sp.bind(program, contract, load(), cfg, "trial", waves=3)
    sp.trace_feedback = dict(parent=sp.base["id"], order=sp.ids, receipt="trace", direct=True,
                             hints=[dict(producer=i, consumer=i+1, priority=10) for i in (2, 6)])
    original = sp.spec
    compound_score = 1

    def score(family, order, parent):
        row = original(family, order, parent)
        row["prediction"] = compound_score if order[1] == 2 and order[5] == 6 else 2
        return row

    monkeypatch.setattr(sp, "spec", score)
    rows, stats = sp.generate([], 0, 8, 41, 128)
    assert stats["fast"] <= 128 and len(rows) <= 8 and stats["trace"]["proposed"] <= 10
    compound = [r for r in rows if r["action"].get("trace_edits")]
    assert len(compound) == 1 and compound[0]["origin"] == "trace"
    assert len(compound[0]["action"]["trace_edits"]) == 2
    assert sum(r["origin"] == "trace" for r in rows) <= 2
    sp.prove(compound[0])
    compound_score = 3
    rows, _ = sp.generate([], 0, 8, 41, 128)
    reserved = [r for r in rows if r["origin"] == "trace"]
    assert len(reserved) == 2 and all("trace_edits" not in r["action"] for r in reserved)
    # Keep candidates eligible in ordinary search after the reserved
    # budget reaches zero, but bound their proposal overhead as well.
    cfg["trace_policy"]["patience"] = 2
    monkeypatch.setattr("asm_opt.micro.online_space.trace_misses", lambda hist: 4)
    rows, stats = sp.generate([], 0, 8, 41, 128)
    assert stats["trace"]["reserved"] == 0
    assert 0 < stats["trace"]["proposed"] <= 2
    assert rows and all(r["origin"] != "trace" for r in rows)
    sp.trace_feedback["direct"] = False
    rows, stats = sp.generate([], 0, 8, 41, 128)
    assert stats["trace"]["proposed"] == 0
    assert rows and not any(r["origin"] == "trace" or "trace_edits" in r["action"] for r in rows)
