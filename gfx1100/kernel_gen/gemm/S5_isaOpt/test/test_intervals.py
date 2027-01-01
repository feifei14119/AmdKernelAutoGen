"""Replay of periodic online diagnostics."""
from S5_isaOpt import intervals


def example(proxy=False, converged=True, eligible=True):
    def row(name, period):
        return dict(id=name, cycles=period * 10, prediction=period * 10,
                    model_assessment=dict(issue_floor=990, period=period, converged=converged,
                                          advisory_rank=True, coverage="heuristic"))
    summary = dict(kernels=[dict(symbol="x", cycles=1200, winner="last", eligible=eligible)])
    cfg = dict(resolution=.005, trace_policy=dict(error=.25))
    stats = dict(periodic=dict(steps=10, paths=[dict(target_ii=100, res_mii=105, rec_mii=95)]),
                 model_scope=dict(shared_simd_proxy=proxy))
    rounds = [dict(symbol="x", base=row("base", 250), rows=[row("a", 180), row("b", 165)], stats=stats),
              dict(symbol="x", rows=[row("last", 154)])]
    return intervals.report(summary, rounds, cfg)["rows"][0]


def test_final_comparison_uses_same_child_and_independent_measurements():
    r = example()
    assert r["issue"] == 99 and r["measured"] == 120
    assert r["constructed"] == "b" and r["constructed_ii"] == 165
    assert r["simulated"] == 154 and r["status"] == "probe_model"
    assert example(proxy=True)["status"] == "unknown_model_scope"
    assert example(converged=False)["simulated"] is None
    assert example(eligible=False)["status"] == "ineligible_clocks"
    assert intervals.report(dict(kernels=[]), [], {})["rows"] == []
