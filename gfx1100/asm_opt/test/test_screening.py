from asm_opt.micro.screening import issue_gate


def test_issue_gate_ignores_reduced_and_unconfirmed_evidence():
    pool = [dict(id=i, model_assessment=dict(issue_floor=i, model_floor=900))
            for i in (0, 105, 106)]
    history = [dict(cycles=100, confirmed=True, advance=True),
               dict(cycles=5, confirmed=False, advance=True)]
    assert issue_gate(pool, history[1:], .05)[0] == pool
    keep, evidence = issue_gate(pool, history, .05)
    assert keep == pool[:2] and evidence["excluded"] == [[106, 106]]


from asm_opt.micro.screening import screen

POLICY = dict(margin=.01, minimum=4, audit=.1, bands=[1.1, 1.2, 1.3, 1.5], shares=[.5, .1])


def proposal(i, value):
    return dict(id=str(i), prediction=value, model_assessment=dict(
        model="score", converged=True, advisory_rank=True, coverage="heuristic"))


def test_bands_audits_and_feedback():
    pool = [proposal(i, v) for i, v in enumerate([100, 115, 125, 140, 151, 200, None])]
    keep, audits, log = screen(pool, [], 5, 1, POLICY)
    assert log["bands"] == [1, 1, 1, 1, 2] and log["unknown"] == 1
    assert pool[-1] in keep and len(audits) == len(log["excluded"]) == 1
    assert (keep, audits, log) == screen(pool, [], 5, 1, POLICY)
    history = [dict(audits[0], cycles=100, round=0, origin="sim_audit")]
    assert screen(pool, history, 5, 1, POLICY)[0] == pool
    assert screen(pool, [], 5, 1, POLICY, proxy=True)[0] == pool
    history = [dict(proposal(i, 100), cycles=c, round=0) for i, c in enumerate([50, 50, 150, 150])]
    assert not screen(pool, history, 5, 1, POLICY)[2]["excluded"]


def test_uncertain_estimate_cannot_set_cutoff():
    weak = proposal(0, 1)
    weak["model_assessment"]["converged"] = False
    pool = [weak, proposal(1, 100)]
    assert screen(pool, [], 2, 1, POLICY)[0] == pool


def test_review_distinguishes_proposals_from_gpu_measurements():
    import pytest
    from asm_opt.micro.screening import review
    pool = [proposal(i, v) for i, v in enumerate([1, 2, 3])]
    _, audit, log = screen(pool, [], 2, 1, POLICY)
    rec = dict(stats=dict(screening=log, pool=3), rows=[])
    assert review([rec])["sampled"] == 1 and not review([rec])["audited"]
    rec["rows"] = [dict(audit[0], origin="sim_audit")]
    assert review([rec])["audited"] == 1
    rec["rows"].append(dict(id=log["excluded"][0], origin="random"))
    with pytest.raises(ValueError, match="leaked"):
        review([rec])
