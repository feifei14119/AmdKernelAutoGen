from asm_opt.micro.feedback import quality, allocate, choose


def test_model():
    x = [
        dict(id=i, cycles=i + 1, prediction=1, family=str(i % 4), features={i})
        for i in range(20)
    ]
    assert quality(x)["weight"] < 0.1
    assert quality([dict(r, prediction=r["cycles"]) for r in x])["weight"] > 0.5
    assert (
        quality([dict(r, prediction=22 - r["cycles"]) for r in x])["pair_accuracy"] == 0
    )
    a = choose(x, 10, 123, 0.25, [])
    assert len({r["id"] for r in a}) == 10 and a == choose(x, 10, 123, 0.25, [])
    assert {"random", "uncertain", "family", "model", "diversity"} == {
        r["origin"] for r in a
    }


def test_allocation():
    g = {i: dict(rate=i, gain=0, trials=3) for i in range(10)}
    a = allocate(g, 100, 16)
    assert min(a.values()) >= 1 and sum(a.values()) == 100 and a[9] > a[0]
    assert sum(allocate(g, 3, 16).values()) == 3


def test_direct_trace_competes_with_unweighted_predictions():
    from asm_opt.micro.feedback import trace_competition
    direct = dict(prediction=20, action=dict(mechanism="trace_move"), trace_weight=1)
    model = dict(prediction=10, action=dict(mechanism="other"))
    assert trace_competition([direct, model], 2) == [model]
    assert trace_competition([direct, dict(model, prediction=20)], 1) == [direct]
    assert not trace_competition([model], 2)
    assert not trace_competition([direct], 0)


def test_trace_misses_counts_rounds_without_penalizing_unmeasured_search():
    from asm_opt.micro.feedback import trace_misses
    def trial(rnd, win=False):
        return dict(round=rnd, action=dict(mechanism="trace_move"), advance=win)
    rows = [trial(1), trial(1), dict(round=2, action=dict(mechanism="other")), trial(3)]
    assert trace_misses(rows) == 2
    assert trace_misses(rows + [trial(3, True), trial(3)]) == 0
    assert trace_misses(rows + [trial(4, True), trial(6)]) == 1


def test_matched_trace_gain_breaks_only_model_ties():
    from asm_opt.micro.feedback import trace_competition
    def row(prediction, gain):
        return dict(prediction=prediction, action=dict(
            mechanism="trace_move", counterfactual=dict(gain=gain)))
    model = dict(prediction=10, action=dict(mechanism="other"))
    assert trace_competition([model, row(10, -1)], 1) == [model]
    assert trace_competition([model, row(10, 1)], 1) == [row(10, 1)]
    assert trace_competition([model, row(11, 2)], 1) == [model]
