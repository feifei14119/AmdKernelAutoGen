import pytest
from asm_opt.trace_feedback import bindings, observations


def test_binding_and_partial_projection():
    code = lambda seq: [dict(encoding=i) for i in seq]
    assert bindings(code("aba"), code("aab"), [2, 0, 1]) == [2, 0, 1]
    assert bindings(code("aba"), code("acba"), [0, 1, 2]) == [None, None, 1, None]
    with pytest.raises(ValueError):
        bindings(code("ab"), code("ab"), [1, 1])


def test_wave_median_timed_range_and_no_pc_fallback():
    def wave(t):
        return dict(sha256=str(t), events=[dict(id=i, stall=v) for i, v in
                    [(0, 500), (1, t), (1, 4), (2, 250), (3, 400)]])
    data = dict(waves=[wave(t) for t in [0, 6, 500]], unit="ATT ticks",
                code_sha256="code", rejected={})
    ev = observations(data, [0, 5, None, 3], (1, 3), "binary", "source")
    assert ev["sites"] == [dict(id=5, ticks=10, confidence=1, hits=6, waves=3)]
    with pytest.raises(ValueError):
        observations(data, [0, 1], (0, 2), "x", "y")


def test_stalled_consumer_can_pull_a_producer_or_hide_a_gap():
    from types import SimpleNamespace
    from asm_opt.frontend import parse
    from asm_opt.trace_feedback import hypotheses, moves
    program = parse("v_add_f32 v3, v1, v2\nv_add_f32 v4, v1, v2\nv_mul_f32 v5, v4, v1\nv_add_f32 v8, v1, v2\ns_endpgm")
    domain = SimpleNamespace(p=program, owner=dict.fromkeys(range(4), 0),
                             graph={"edges": [SimpleNamespace(kind="RAW", src=1, dst=2)]},
                             regions=[(list(range(4)),)],
                             accepts=lambda x: x.index(1) < x.index(2))
    site = dict(id=2, ticks=12, confidence=.5)
    hints = hypotheses(domain, dict(sites=[site]), [], 8)
    assert hints[0]["kind"] == "raw"
    rows = list(moves(domain, list(range(5)), hints, 8))
    assert rows and all(domain.accepts(seq) and seq[-1] == 4 for seq, _ in rows)
    assert any(seq.index(2) - seq.index(1) > 1 for seq, _ in rows)
    assert not list(moves(domain, list(range(5)), [], 8))


def test_local_unique_projection_and_proof_reorder():
    from asm_opt.trace_feedback import project
    def code(seq):
        return [dict(encoding=k, asm="s_branch" if k == "|" else "op") for k in seq]
    row = dict(order=list(range(5)))
    assert project(code("ab|ab"), code("acb|abb"), row) == [0, None, 1, None, 3, None, None]
    row["proof"] = dict(depctr=dict(merged_order=[1, 0, 2, 4, 3], moves={}, limits={}))
    assert project(code("ab|ab"), code("ba|ba"), row) == [1, 0, 2, 4, 3]


def test_trace_dependency_packet_in_permuted_region():
    from types import SimpleNamespace
    from asm_opt.frontend import parse
    from asm_opt.trace_feedback import moves
    program = parse("v_add_f32 v3, v1, v2\nv_add_f32 v4, v1, v2\nv_mul_f32 v5, v4, v1\nv_add_f32 v8, v5, v2\ns_endpgm")
    edges = [SimpleNamespace(kind="RAW", src=i, dst=i+1) for i in (1, 2)]
    domain = SimpleNamespace(p=program, owner=dict.fromkeys(range(4), 0),
                             graph={"edges": edges}, regions=[(list(range(4)),)],
                             accepts=lambda x: x.index(1) < x.index(2) < x.index(3))
    order = [0, 1, 2, 3, 4]
    hints = [dict(producer=2, consumer=3)]
    rows = list(moves(domain, order, hints, 2))
    assert rows[0][0] == [1, 2, 0, 3, 4]
    assert rows[0][1]["packet"] == [1, 2]
    assert len(rows) <= 2 and all(domain.accepts(x) and x[-1] == 4 for x, _ in rows)
    assert order == [0, 1, 2, 3, 4]


def test_disjoint_edits_are_checked_together():
    from types import SimpleNamespace
    from asm_opt.trace_feedback import coordinated
    order = list(range(9))
    hints = [dict(producer=i, consumer=i+1) for i in (1, 2, 6)]
    domain = SimpleNamespace(owner=dict.fromkeys(order, 0), accepts=lambda seq: True)
    trial, action = coordinated(domain, order, hints, 1)
    assert trial == [1, 0, 2, 3, 4, 6, 5, 7, 8]
    assert [e["moved"] for e in action["trace_edits"]] == [1, 6]
    domain.accepts = lambda seq: sum(i != j for i, j in enumerate(seq)) <= 2
    assert coordinated(domain, order, hints, 1) is None


def test_parent_queue_ownership_and_nested_projection(monkeypatch):
    from types import SimpleNamespace
    from asm_opt.micro import directions, tiered
    from asm_opt.trace_feedback import parent_constraints, verified_projection
    proof = dict(control="tag", prefix_proof=dict(guards=[1]),
                 ready_gap=dict(order=[2, 1, 0]))
    row = dict(family="child", order=[0, 1], proof=proof)
    code = lambda seq: [dict(encoding=i) for i in seq]
    assert verified_projection(code("aa"), code("aba"), row) == [1, None, 0]
    assert verified_projection(code("aa"), code("abc"), row) == [1, None, None]
    space = SimpleNamespace(paths="baseline", controls={"child": (None, proof, "loops")},
                            prove=lambda r: (SimpleNamespace(code="aba"), proof))
    monkeypatch.setattr(tiered, "proposal_model", lambda s: None)
    monkeypatch.setattr(tiered, "compile_paths", lambda p, loops, model: loops)
    def constraints(paths, order):
        if paths == "baseline":
            assert order == [1, 0]
            return []
        assert paths == "loops" and order == [0, 1, 2]
        return [dict(producer=i, consumer=2) for i in (0, 1)]
    monkeypatch.setattr(directions, "constraints", constraints)
    assert list(parent_constraints(space, dict(order=[1, 0]))) == []
    assert list(parent_constraints(space, row)) == [dict(producer=1, consumer=0)]


def test_compound_parent_uses_observed_context_not_flat_positions():
    from asm_opt.trace_feedback import local_context, changed_context
    parent = dict(id="parent", order=[0, 1, 2, 3],
                  proof=dict(prefix_proof={}, ready_gap=dict(order=[2, 0, 1, 3])))
    receipt = dict(parent="parent", observation=dict(sites=[
        dict(id=1, ticks=12, confidence=.5), dict(id=3, ticks=2, confidence=1)]))
    hot = local_context(parent, receipt)
    assert hot == {1: (0, 6), 3: (1, 2)}
    assert not local_context(dict(parent, id="other"), receipt)
    assert changed_context(hot, parent["order"], parent["proof"]) == 0
    child = dict(prefix_proof=parent["proof"], braid=dict(order=[1, 0, 2, 3]))
    assert changed_context(hot, parent["order"], child) == .75


def test_counterfactual_is_a_matched_steady_window():
    from asm_opt.trace_feedback import counterfactual
    assessment = dict(coverage="heuristic", converged=True, advisory_rank=True, model="cpu")
    base = dict(id="a", model_assessment=assessment, prediction=30)
    alternative = dict(parent="a", model_assessment=assessment, prediction=24)
    delta = counterfactual(base, alternative, proxy=False)
    assert delta["gain"] == 6 and delta["advisory"] and delta["unit"] == "SCLK/window"
    assert not counterfactual(base, alternative, proxy=True)
    assert not counterfactual(base, dict(alternative, parent="b"), proxy=False)
    for change in (dict(model="other"), dict(converged=False), dict(unknown=True)):
        invalid = dict(alternative, model_assessment=dict(assessment, **change))
        assert not counterfactual(base, invalid, proxy=False)


def test_dynamic_chain_pulls_unstalled_producer_without_rewriting_counter():
    from asm_opt.trace_feedback import stall_chains, hypotheses, local_context, moves
    from asm_opt.frontend import parse
    from asm_opt.analysis import dependencies
    from types import SimpleNamespace
    program = parse("v_add_f32 v8, v2, v3\nv_mul_f32 v4, v2, v1\nv_add_f32 v5, v4, v1\ns_endpgm")
    order = list(range(4))
    events = [dict(id=i, pc=4*i, text=x.text, issue=32*i, stall=10 if i==2 else 0)
              for i, x in enumerate(program.code)]
    data = dict(unit="ATT ticks", waves=[dict(wave="a", events=events)])
    evidence = dict(sites=[dict(id=2, ticks=10, confidence=1)],
                    chains=stall_chains(program, data, order, [0, 3]))
    hot = local_context(dict(id="a", order=order), dict(parent="a", observation=evidence))
    assert hot[1] == (0, 10) and hot[2] == (1, 20)
    domain = SimpleNamespace(p=program, graph=dependencies(program),
                             owner=dict.fromkeys(range(3), 0), regions=[([0, 1, 2],)],
                             accepts=lambda trial: trial.index(1) < trial.index(2))
    hints = hypotheses(domain, evidence, [], 3)
    assert hints[0]["critical_ticks"] == 10 and hints[0]["producer"] == 1
    assert next(moves(domain, order, hints, 1))[0] == [1, 0, 2, 3]
    # An edited instruction with no verified static identity contributes
    # no causal direction, even if the binary instruction exists.
    unmapped = stall_chains(program, data, [0, None, 2, 3], [0, 3])
    assert not any(c["confidence"] for c in unmapped["causes"])


def test_slack_discount_never_invents_a_producer():
    from asm_opt.trace_feedback import chain_weights, hypotheses
    from types import SimpleNamespace
    site = dict(id=1, ticks=10, confidence=1)
    cause = dict(producer=0, consumer=1, ticks=10, confidence=.5,
                 critical_fraction=0, slack=10, kind="RAW")
    data = dict(sites=[site], chains=dict(causes=[cause]))
    assert chain_weights(data)[0, 1, "RAW"] == 2.5
    assert not chain_weights(data, critical_only=True)
    cause.update(local_critical_fraction=1, local_slack=0)
    assert chain_weights(data, critical_only=True)[0, 1, "RAW"] == 5
    cause.update(local_critical_fraction=0, local_slack=30)
    assert chain_weights(data)[0, 1, "RAW"] == 1.25
    cause.update(producer=None, kind="outside_window", confidence=0)
    domain = SimpleNamespace(graph=dict(edges=[SimpleNamespace(src=0, dst=1, kind="RAW")]),
                             regions=[([0, 1],)], owner={0:0, 1:0})
    assert not chain_weights(data)
    assert not hypotheses(domain, data, [dict(producer=0, consumer=1, kind="scoreboard")], 2)
