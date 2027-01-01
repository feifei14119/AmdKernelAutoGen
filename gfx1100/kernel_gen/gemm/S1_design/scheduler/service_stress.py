"""Rebuild one calendar at a user-defined adverse service endpoint."""

from math import isfinite
from . import control_envelope, counter_calendar, locality
from .scenarios import profiles

POLICY = "joint-read-and-latency-v1"


def endpoint(hw, amount):
    if type(amount) not in (int, float) or not isfinite(amount) or not 0 < amount < 1:
        raise ValueError("invalid service stress fraction")
    factors = {
        k: 1 - amount
        for k in (
            "gl1_read_GBs",
            "gl2_read_GBs",
            "mall_read_GBs",
            "dram_read_GBs",
            "scalar_read_GBs",
            "lds_stream_GBs",
        )
        if k in hw
    }
    for k in ("latency", "barrier_cycles", "lds_completion_cycles"):
        factors[k] = 1 + amount
    return dict(profiles(hw, {"adverse": factors}))["adverse"]


def check_base(ir, problem, hw, period, plan):
    # Keep the adverse start times and service order. Metrics and completion
    # watermarks may differ, so do not compare them to the adverse values.
    if plan["period"] != period:
        raise ValueError("stress period mismatch")
    for profile in (hw, *(locality.scenario(hw, k) for k in locality.CASES)):
        counter_calendar.check_timing(
            ir, problem, profile, plan, plan["counter_calendar"], compare=False
        )


def audit(ir, problem, hw, period):
    stress = endpoint(hw, hw["service_stress"])
    proof = dict(policy=POLICY)
    cases = {
        k: locality.measurements(ir, problem, locality.scenario(stress, k))
        for k in locality.CASES
    }
    plan = control_envelope.audit(ir, problem, stress, period, cases)
    if plan["status"] != "constructed":
        return dict(proof, status=plan["status"], stage=plan["stage"])
    if plan["counter_calendar"]["status"] != "constructed":
        return dict(proof, status="unresolved", stage="counter")
    try:
        check_base(ir, problem, hw, period, plan)
    except ValueError:
        return dict(proof, status="unresolved", stage="base_replay")
    return dict(proof, status="constructed", plan=plan)


def replay(ir, problem, hw, period, proof):
    if proof.get("policy") != POLICY:
        raise ValueError("unknown stress policy")
    if proof.get("status") != "constructed":
        if proof != audit(ir, problem, hw, period):
            raise ValueError("stress failure not reproducible")
        return
    plan = proof["plan"]
    if (
        plan.get("status") != "constructed"
        or plan.get("counter_calendar", {}).get("status") != "constructed"
    ):
        raise ValueError("stress calendar missing")
    stress = endpoint(hw, hw["service_stress"])
    control_envelope.replay(ir, problem, stress, period, plan)
    check_base(ir, problem, hw, period, plan)
