"""Freeze scenario-specific traffic and check successful service calendars."""

from copy import deepcopy

import pytest

from gemm_types import Problem, Tile
from gemm_model import evaluate_pipeline
from gemm_pipeline import lower_pipeline, analyze_resources
from hardware import load_profile
from scheduler.graph import Graph, Structure
from scheduler.synthesis import uniform_product
from scheduler.locality import CASES, assess, replay_cases


@pytest.fixture
def case():
    p = Problem(768, 1024, 640, "fp16", "rcr", (0, 0, 0))
    t = Tile(2, 2, 4, 4, 32, True, 0, False, 2, 0, 2, 1, 1)
    hw = dict(
        load_profile(None),
        transfer_objective=True,
        war_release="last_issue",
        bound_revision=3,
    )
    g = Graph(p, t, uniform_product(t, Structure("AB", 1, 1, 1)))
    ir = lower_pipeline(p, t, 1, graph=g, order=g.reference())
    analyze_resources(ir, hw)
    period = evaluate_pipeline(ir, hw)["coreloop"]["cycles"]
    return ir, p, hw, period


@pytest.mark.parametrize("name", CASES)
def test_recompute_scenario_metrics_and_period(case, name):
    record = {name: assess(*case, name)}
    replay_cases(*case, record, (name,))
    with pytest.raises(ValueError):
        replay_cases(*case, {}, (name,))
    for key in ("pressure", "cycles", "l2_cycles", "rate_Tops"):
        bad = deepcopy(record)
        bad[name][key] += 1
        with pytest.raises(ValueError):
            replay_cases(*case, bad)
    bad = deepcopy(record)
    bad[name]["service"] = {"status": "constructed"}
    with pytest.raises(ValueError):
        replay_cases(*case, bad)


def test_detect_damaged_wait_policy_and_service_calendar(case):
    from scheduler.synthesis import Product

    hw = case[2]
    p = Problem(576, 1024, 320, "fp16", "rcr", (0, 0, 0))
    t = Tile(2, 2, 3, 4, 16, True, 0, False, 3, 0, 2, 1, 2)
    s = Product(
        "AB",
        3,
        1,
        1,
        ((2, 2, 2), (1, 2, 1, 2)),
        ((0, 4, 8), (1, 2, 3), (5, 9), (6, 7), (10,), (11,)),
        ((1, 1, 1), (1, 1, 1, 1)),
        (("A", 2, 3, 3, 1), ("B", 2, 2, 3, 1)),
    )
    g = Graph(p, t, s)
    ir = lower_pipeline(p, t, 2, graph=g, order=g.reference())
    analyze_resources(ir, hw)
    args = ir, p, hw, evaluate_pipeline(ir, hw)["coreloop"]["cycles"]
    a = assess(*args)
    assert a["service"]["status"] == "constructed"
    replay_cases(*args, {"independent_panels": a})
    for key, value in (("control_policy", None), ("period", 0), ("starts", [])):
        bad = deepcopy(a)
        bad["service"][key] = value
        with pytest.raises(ValueError):
            replay_cases(*args, {"independent_panels": bad})


def test_common_calendar_compares_each_fixed_witness_across_profiles(monkeypatch):
    from scheduler import service_schedule
    from scheduler.locality import common_calendar

    # A different successful calendar for each case need not imply
    # a common service order. Reject every witness missing one profile.
    def replay(ir, problem, hw, period, witness, *, conservative):
        assert conservative
        group = hw.get("share_panels_within_sa", True)
        lines = hw.get("retain_neighbor_lines", True)
        if witness["exclude"] == (group, lines):
            raise ValueError("incompatible reservation")

    monkeypatch.setattr(service_schedule, "replay", replay)
    record = {
        name: dict(cycles=10, service=dict(status="constructed", exclude=(True, True)))
        for name in CASES
    }
    record["conservative_service"] = dict(status="constructed", exclude=(False, False))
    assert common_calendar(None, None, {}, 10, record)["status"] == "unresolved"
    record["separate_k_lines"]["service"]["exclude"] = None
    assert common_calendar(None, None, {}, 10, record) == dict(
        status="constructed", sources=["separate_k_lines"]
    )
    record["separate_both"]["cycles"] = 11
    assert common_calendar(None, None, {}, 10, record)["stage"] == "longer_period"


def test_service_contract_binds_missing_and_substituted_evidence():
    from copy import deepcopy
    from scheduler.locality import SERVICE_CONTRACT, check_evidence, evidence_digest

    profile = dict(service_contract=SERVICE_CONTRACT)
    report = dict(
        traversal={"order": "M"},
        joint_service={"status": "constructed"},
        conservative_service={"status": "constructed"},
        common_calendar=dict(status="constructed", sources=["nominal"]),
    )
    row = dict(
        ir_sha256="ir-one",
        assessment=report,
        model={"coreloop": {"bound": {"math_fraction": 1}}},
        service_sha256=evidence_digest("ir-one", report),
    )
    check_evidence(profile, row)
    for key in report:
        bad = deepcopy(row)
        del bad["assessment"][key]
        with pytest.raises(ValueError):
            check_evidence(profile, bad)
    for bad in [
        dict(row, ir_sha256="ir-two"),
        dict(row, service_sha256=None),
        dict(row, assessment=dict(report, common_calendar=dict(status="unresolved"))),
    ]:
        with pytest.raises(ValueError):
            check_evidence(profile, bad)
    with pytest.raises(ValueError):
        check_evidence({}, row)
    del row["service_sha256"]
    with pytest.raises(ValueError):
        check_evidence(profile, row)
    check_evidence({}, row)


def test_rederive_product_fields_from_ir_even_with_matching_digest(case):
    from scheduler.locality import SERVICE_CONTRACT, check_product_evidence
    from scheduler.selection import rotation_period
    from scheduler.traversal import scan

    ir, problem, hw, _ = case
    hw = dict(hw, service_contract=SERVICE_CONTRACT)
    plan = dict(profile=hw, constraints={"mode": "peek-perf", "synthesis_space": {}})
    orders = ["N", "M"]
    fast, report = scan(ir, problem, hw, orders)
    plan["constraints"]["synthesis_space"]["grid_orders"] = orders
    ir = dict(ir, m_fast=fast)
    a = dict(traversal=report, rotation_tiles=rotation_period(ir))
    check_product_evidence(plan, {"assessment": a}, ir, problem)
    for key in a:
        bad = dict(a)
        bad.pop(key)
        with pytest.raises(ValueError):
            check_product_evidence(plan, {"assessment": bad}, ir, problem)
    for bad in (
        dict(a, rotation_tiles=a["rotation_tiles"] + 1),
        dict(a, conservative_service={"status": "unresolved"}),
        dict(a, traversal=dict(report, services_per_tile={})),
    ):
        with pytest.raises(ValueError):
            check_product_evidence(plan, {"assessment": bad}, ir, problem)
    plan["constraints"]["mode"] = "fixed"
    check_product_evidence(
        plan, {"assessment": {"rotation_tiles": rotation_period(ir)}}, ir, problem
    )


def test_failed_service_cannot_veto_independent_check():
    from scheduler.locality import needs_cases

    row = dict(traversal={"order":"M"}, conservative_service=dict(status="unresolved",stage="issue"))
    assert not needs_cases({},row)
    profile=dict(independent_control=True)
    assert needs_cases(profile,row)
    assert not needs_cases(profile,dict(traversal=row["traversal"]))
    assert not needs_cases(profile,dict(row,traversal=None))
