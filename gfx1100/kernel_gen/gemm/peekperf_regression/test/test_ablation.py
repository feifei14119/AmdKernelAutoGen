P = dict(captures=3, patience=2, error=.25, improvement=.02, sites=8, share=.1, proposals=8)


def test_control_budgets_and_independence():
    from peekperf_regression.trace_ablation import budget, control
    config = dict(online=dict(trace_policy=P, sim_filter={"minimum": 16}, max_gpu=128,
                              max_fast=512, max_seconds=60, batches=[3], seed=7, protocol="test",
                              prefetch_workers=2, round_prefetch_workers=3))
    sim, static = [control(config, name)["online"] for name in ("sim", "static")]
    assert budget(sim) == budget(static) == budget(config["online"])
    assert budget(sim) != budget(dict(sim, prefetch_workers=0))
    assert budget(sim) != budget(dict(sim, round_prefetch_workers=0))
    assert sim["max_gpu"] == static["max_gpu"] == 128
    assert "sim_filter" in sim and "sim_filter" not in static
    assert static["static_proposals"] and "trace_policy" in config["online"]
