import pytest
from S5_isaOpt.trace_policy import trigger, validate

P = dict(captures=3, patience=2, error=.25, improvement=.02, sites=8, share=.1, proposals=8)


def test_budget_and_causal_history():
    cfg = dict(trace_policy=P)
    validate(cfg)
    assert not cfg["prefetch_workers"] and not cfg["round_prefetch_workers"]
    assert trigger(P, []) == "baseline"
    row = dict(stats={"capture": {"round": 0}}, rows=[], quality={})
    assert trigger(P, [row]) is None
    assert trigger(P, [row, dict(row, stats={})]) == "plateau"
    active = dict(row, rows=[dict(advance=True, increment=.03)])
    assert trigger(P, [active]) == "advance"
    assert trigger(P, [active, active, active]) is None
    mismatch = dict(row, stats={}, rows=[dict(advance=True, increment=.01)], quality=dict(mape=.5))
    assert trigger(P, [row, mismatch]) == "prediction_error"
    with pytest.raises(ValueError):
        validate(dict(trace_policy=dict(P, share=2)))


def test_audit_rejects_missing_baseline(tmp_path):
    from S5_isaOpt.trace_policy import audit
    with pytest.raises(ValueError, match="trigger"):
        audit(tmp_path, dict(config=dict(trace_policy=P)), [dict(symbol="x", stats={})])


def test_seed_before_feedback_and_repeated_deferral(tmp_path):
    from S5_isaOpt.trace_policy import audit
    first = dict(symbol="x", round=0, stats=dict(trace_deferred=True, periodic={}), rows=[])
    assert trigger(P, [first]) == "seed"
    context = dict(config=dict(trace_policy=P, periodic_seeds=6))
    audit(tmp_path, context, [first])
    with pytest.raises(ValueError, match="deferral"):
        audit(tmp_path, context, [first, first])


def test_feedback_retains_only_reprovable_controls(monkeypatch):
    from types import SimpleNamespace
    from S5_isaOpt import trace_policy
    space = SimpleNamespace(symbol="x", cfg=dict(trace_policy=P), base=dict(id="base", order=[0,1]),
                            domain=SimpleNamespace(accepts=lambda order: True))
    row = dict(id="winner", order=[1,0], advance=True, proof=dict(control="id", lgkm=dict(fixes={})))
    monkeypatch.setattr(trace_policy, "capture", lambda *args: dict(parent="winner", hints=[]))
    trace_policy.guide(space, None, None, None, None, [row], [], 1)
    assert space.trace_feedback["control"] is row
    del row["proof"]["lgkm"]
    trace_policy.guide(space, None, None, None, None, [row], [], 1)
    assert space.trace_feedback["parent"] == "winner"
    assert not space.trace_feedback["direct"]
    assert space.trace_feedback["control"] is None


def test_seed_replay_uses_verified_original(tmp_path, monkeypatch):
    from S5_isaOpt import trace_policy as policy
    folder = tmp_path / "feedback-first"
    folder.mkdir()
    original = folder / "base.co"
    original.write_bytes(b"baseline")
    receipt = folder / "receipt.json"
    receipt.write_text("{}")
    base = dict(id="base", kernel="x", order=[0, 1], plain_sha256=policy.sha(original))
    winner = dict(id="seed", advance=True, order=[1, 0])
    first = dict(symbol="x", round=0, stats=dict(trace_deferred=True, periodic={}),
                 base=base, rows=[winner])
    evidence = dict(parent="seed", reason="seed", round=1, folder=folder.name,
                    receipt=policy.sha(receipt), projection=2, hints=[],
                    observation=dict(window=[0, 2]))
    log = dict(receipt=policy.digest(evidence), proposed=0)
    second = dict(base=base, symbol="x", round=1, stats=dict(capture=evidence, trace=log), rows=[])
    context = dict(config=dict(trace_policy=P, periodic_seeds=6))

    def inspect(tmp, path, kernel, order):
        assert path == original and order == base["order"]
        return dict(pcs=["original"])

    def analyze(folder, pcs, row, window, **kwargs):
        assert pcs == ["original"] and row == winner
        return dict(window=window)

    monkeypatch.setattr(policy, "inspect_binary", inspect)
    monkeypatch.setattr(policy, "analyze", analyze)
    policy.audit(tmp_path, context, [first, second])
    original.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="original ATT drift"):
        policy.audit(tmp_path, context, [first, second])


def test_compound_trace_audit(monkeypatch, tmp_path):
    from S5_isaOpt import trace_policy as policy
    folder = tmp_path / "feedback-test"
    folder.mkdir()
    receipt = folder / "receipt.json"
    receipt.write_text("{}")
    base = dict(id="base", kernel="trial", order=list(range(6)))
    hints = [dict(producer=i, consumer=i+1) for i in (1, 4)]
    edits = [dict(observation=h, moved=h["producer"], delta=-1) for h in hints]
    action = dict(mechanism="trace_move", trace_edits=edits, **edits[0])
    child = dict(parent="base", order=[1, 0, 2, 4, 3, 5], action=action)
    evidence = dict(parent="base", reason="baseline", round=0, folder=folder.name,
                    receipt=policy.sha(receipt), projection=2, hints=hints,
                    observation=dict(window=[0, 6]))
    log = dict(receipt=policy.digest(evidence), proposed=1)
    record = dict(base=base, symbol="trial", round=0, stats=dict(capture=evidence, trace=log),
                  rows=[child])
    monkeypatch.setattr(policy, "inspect_binary", lambda *args: dict(pcs=[]))
    monkeypatch.setattr(policy, "analyze", lambda *args, **kw: evidence["observation"])
    context = dict(config=dict(trace_policy=P))
    policy.audit(tmp_path, context, [record])
    edits[1]["delta"] = 1
    with pytest.raises(ValueError, match="order drift"):
        policy.audit(tmp_path, context, [record])
    edits[1]["observation"] = {}
    with pytest.raises(ValueError, match="unbound compound"):
        policy.audit(tmp_path, context, [record])


def test_counterfactual_receipt_is_bound_to_recorded_estimates(monkeypatch, tmp_path):
    from S5_isaOpt import trace_policy as policy
    from asm_opt.trace_feedback import counterfactual
    folder = tmp_path / "feedback-window"
    folder.mkdir()
    receipt = folder / "receipt.json"
    receipt.write_text("{}")
    estimate = dict(model="test", coverage="heuristic", advisory_rank=True, converged=True)
    base = dict(id="origin", kernel="target", order=[0, 1], prediction=30, model_assessment=estimate)
    hint = dict(producer=0, consumer=1, critical_ticks=3)
    action = dict(mechanism="trace_move", observation=hint)
    child = dict(parent="origin", order=[1, 0], action=action, model_assessment=estimate, prediction=27)
    action["counterfactual"] = counterfactual(base, child, proxy=False)
    evidence = dict(parent="origin", reason="baseline", round=0, folder=folder.name,
                    receipt=policy.sha(receipt), projection=4, hints=[hint],
                    observation=dict(window=[0, 2]))
    log = dict(receipt=policy.digest(evidence), proposed=1)
    stats = dict(capture=evidence, trace=log, model_scope=dict(shared_simd_proxy=False))
    record = dict(base=base, symbol="target", round=0, stats=stats, rows=[child])
    monkeypatch.setattr(policy, "inspect_binary", lambda *args: dict(pcs=[]))
    monkeypatch.setattr(policy, "analyze", lambda *args, **kw: evidence["observation"])
    context = dict(config=dict(trace_policy=P))
    policy.audit(tmp_path, context, [record])
    action["counterfactual"]["gain"] = 0
    with pytest.raises(ValueError, match="comparison drift"):
        policy.audit(tmp_path, context, [record])


def test_parent_change_expires_hints_and_co_mismatch_rejects_binding():
    from types import SimpleNamespace
    from S5_isaOpt import trace_policy as policy
    base = dict(id="base", order=[0, 1], plain_sha256="co", source_sha256="src")
    space = SimpleNamespace(base=base, domain=SimpleNamespace(accepts=lambda order: True))
    evidence = dict(projection=4, parent="base", hints=[dict(producer=0, consumer=1)],
                    observation=dict(co="co", source="src", sites=[dict(id=1, confidence=1, ticks=4)]))
    policy.bind(space, [], evidence)
    assert space.trace_feedback["direct"] and space.trace_feedback["hot"]
    winner = dict(id="other", order=[1, 0], advance=True)
    policy.bind(space, [winner], evidence)
    expired = space.trace_feedback
    assert expired["expired"] and expired["receipt"] == policy.digest(evidence)
    assert not any(expired[k] for k in ("hot", "hints", "control", "direct"))
    for field in ("co", "source"):
        with pytest.raises(ValueError, match="parent artifact drift"):
            policy.bind(space, [], dict(evidence, observation=dict(evidence["observation"], **{field:"wrong"})))


def test_trace_preset_only_enables_feedback():
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "config"
    default = json.loads((root / "online_joint.json").read_text())
    traced = json.loads((root / "online_joint_trace.json").read_text())
    assert "trace_policy" not in default["online"]
    assert traced["online"].pop("trace_policy")
    assert default == traced
