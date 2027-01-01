"""Audit reliance on same-SA panel sharing without changing the nominal rank."""

from collections import defaultdict
from math import isclose

from gemm_model import evaluate_pipeline
from .service_schedule import schedule
from .scenarios import cohorts


def independent_panels(hw):
    # Keep actual hierarchy sizes, access widths and scenario bandwidth.
    return dict(hw, share_panels_within_sa=False)


def scenario(hw, name):
    """Alter only the stated reuse assumptions, never the hardware snapshot."""
    if name == "independent_panels":
        return independent_panels(hw)
    if name == "separate_k_lines":
        return dict(hw, retain_neighbor_lines=False)
    if name == "separate_both":
        return dict(independent_panels(hw), retain_neighbor_lines=False)
    raise ValueError(name)


CASES = {
    "independent_panels": "无 SA 内跨 TG 共享",
    "separate_k_lines": "相邻 K 面板不复用缓存行",
    "separate_both": "同时去掉两种共享",
}


def measurements(ir, problem, profile):
    loop = evaluate_pipeline(ir, profile)["coreloop"]
    return dict(
        cycles=loop["cycles"],
        rate_Tops=loop["rate_Tops"],
        pressure=loop["bound"]["transfer_pressure"],
        l2_cycles=loop["bound"]["services"]["L2 读"],
    )


def assess(ir, problem, hw, period, name="independent_panels"):
    profile = scenario(hw, name)
    result = measurements(ir, problem, profile)
    if isclose(result["cycles"], period, rel_tol=1e-9):
        result["service"] = schedule(
            ir, problem, profile, period, conservative=True, perturb=False
        )
    else:
        result["service"] = dict(status="not_attempted", stage="longer_period")
    return result


def frontier(rows, name="independent_panels", *, controlled=False):
    """One witness per nominal vs unshared pressure tradeoff at peak."""
    groups = defaultdict(list)
    for r in rows:
        proof = (r.get("control_calendar", {}) if controlled
                 else r.get(name, {}).get("service", {}))
        if proof.get("status") == "constructed":
            groups[r["waves"]].append(r)
    for pool in groups.values():
        best = min(r["ranks"]["nominal"] for r in pool)
        tied = [r for r in pool if r["ranks"]["nominal"] == best]
        nominal = {
            r["id"]: k
            for k, r in cohorts(tied, lambda r: r["bound"]["transfer_pressure"])
        }
        other = {r["id"]: k for k, r in cohorts(tied, lambda r: r[name]["pressure"])}
        least = float("inf")
        for row in sorted(
            tied, key=lambda r: (nominal[r["id"]], other[r["id"]], r["rank"])
        ):
            pressure = other[row["id"]]
            if pressure < least:
                yield row
                least = pressure


def needs_cases(profile, assessment):
    """A greedy service failure cannot rule out a different control order."""
    service=assessment.get("conservative_service")
    return bool(assessment.get("traversal") and service and (
        profile.get("independent_control") or service.get("status") == "constructed"
    ))


def replay_cases(ir, problem, hw, period, assessment, required=()):
    """Recompute traffic under each declared hypothesis before replay."""
    from .service_schedule import replay, CONTROL_POLICY

    for name in CASES:
        if name not in assessment and name not in required:
            continue
        result = assessment.get(name)
        profile = scenario(hw, name)
        expected = measurements(ir, problem, profile)
        if not isinstance(result, dict) or any(
            result.get(k) != v for k, v in expected.items()
        ):
            raise ValueError(f"局部性对照 {name} 与冻结流水不符")
        service = result.get("service", {})
        if not isclose(expected["cycles"], period, rel_tol=1e-9):
            if service != dict(status="not_attempted", stage="longer_period"):
                raise ValueError(f"局部性对照 {name} 超出名义周期")
            continue
        if (
            not isinstance(service, dict)
            or service.get("status") not in {"constructed", "unresolved"}
            or service.get("control_policy") != CONTROL_POLICY
        ):
            raise ValueError(f"局部性对照 {name} 的控制假设或状态无效")
        if service["status"] == "constructed":
            replay(ir, problem, profile, period, service, conservative=True)

    if "control_calendar" in assessment:
        from .control_envelope import POLICY, replay as replay_control
        proof = assessment["control_calendar"]
        if not isinstance(proof, dict) or proof.get("policy") != POLICY:
            raise ValueError("标量控制假设无效")
        if proof.get("status") == "constructed":
            if "counter_envelope" in hw:
                from .counter_calendar import POLICY as COUNTER_POLICY
                if hw["counter_envelope"] != COUNTER_POLICY or "counter_calendar" not in proof:
                    raise ValueError("缺少等待计数对照")
            replay_control(ir, problem, hw, period, proof)
        elif proof.get("status") not in ("unresolved", "not_attempted"):
            raise ValueError("标量控制证明状态无效")

    full = assessment.get("control_calendar", {}).get("counter_calendar", {}).get("status") == "constructed"
    expected = bool(hw.get("nominal_control") and "control_calendar" in assessment and not full)
    if expected != ("nominal_control" in assessment):
        raise ValueError("名义控制检查的适用范围不符")
    if expected:
        from .control_envelope import POLICY, replay as replay_control
        local = assessment["nominal_control"]
        if local.get("policy") != POLICY or local.get("status") not in ("constructed", "unresolved"):
            raise ValueError("名义控制检查无效")
        if local["status"] == "constructed":
            if "counter_calendar" not in local:
                raise ValueError("缺少名义等待检查")
            replay_control(ir, problem, hw, period, local, nominal=True)
    if bool(hw.get("service_stress") and full) != ("service_stress" in assessment):
        raise ValueError("联合扰动检查的适用范围不符")
    if "service_stress" in assessment:
        from .service_stress import replay as replay_stress
        replay_stress(ir, problem, hw, period, assessment["service_stress"])
    if "common_calendar" in assessment:
        if assessment["common_calendar"] != common_calendar(
            ir, problem, hw, period, assessment
        ):
            raise ValueError("跨情景统一时间表与回放不一致")


def common_calendar(ir, problem, hw, period, assessment):
    """Try the same operation and resource start times in every scenario.

    Check every known witness. An unsuccessful search does not exclude a
    different calendar, nor does a successful one prove ISA issue timing.
    """
    from .service_schedule import replay

    if any(
        not isclose(assessment[name]["cycles"], period, rel_tol=1e-9) for name in CASES
    ):
        return dict(status="not_attempted", stage="longer_period")
    profiles = {"nominal": hw, **{name: scenario(hw, name) for name in CASES}}
    choices = {
        "nominal": assessment["conservative_service"],
        **{name: assessment[name]["service"] for name in CASES},
    }
    successful = []
    for name, witness in choices.items():
        if witness.get("status") != "constructed":
            continue
        for profile in profiles.values():
            try:
                replay(ir, problem, profile, period, witness, conservative=True)
            except ValueError:
                break
        else:
            successful.append(name)
    return dict(
        status="constructed" if successful else "unresolved", sources=successful
    )


SERVICE_CONTRACT = "periodic-service-evidence-v1"


def evidence_digest(identity, assessment):
    """Bind the pre-ranking service evidence to one archived physical IR."""
    from gemm_pipeline import frozen_digest

    fields = (
        "traversal",
        "rotation_tiles",
        "joint_service",
        "conservative_service",
        *CASES,
        "common_calendar",
        "control_calendar",
        "nominal_control",
        "service_stress",
    )
    return frozen_digest(
        [identity, {k: assessment[k] for k in fields if k in assessment}]
    )


def check_evidence(profile, row):
    """Legacy plans did not declare or bind complete service evidence."""
    version = profile.get("service_contract")
    if "service_contract" not in profile and "service_sha256" not in row:
        return
    a = row.get("assessment")
    if (
        version != SERVICE_CONTRACT
        or not isinstance(a, dict)
        or row.get("service_sha256") != evidence_digest(row["ir_sha256"], a)
    ):
        raise ValueError("冻结服务证明缺失或与候选不一致")
    if row["model"]["coreloop"]["bound"].get("math_fraction", 0) >= 1 - 1e-10:
        for field in ("joint_service", "conservative_service"):
            if a.get(field, {}).get("status") not in ("constructed", "unresolved"):
                raise ValueError("缺少满发射服务构造状态")
        if (
            needs_cases(profile, a)
            and ("common_calendar" not in a or
                 ("control_envelope" in profile and "control_calendar" not in a))
        ):
            raise ValueError("缺少跨情景统一时间表检查")


def check_product_evidence(plan, row, ir, problem):
    """Derive applicability from physical data, never from the report itself."""
    from .selection import rotation_period
    from .traversal import scan
    from .service_schedule import CONTROL_POLICY

    profile = plan["profile"]
    if "service_contract" not in profile:
        return
    a = row["assessment"]
    product = "rings" in ir
    expected = rotation_period(ir) if product else None
    if a.get("rotation_tiles") != expected:
        raise ValueError("物理轮换周期与冻结 IR 不一致")

    constraints = plan["constraints"]
    if product and constraints["mode"] == "peek-perf":
        # Peak enumeration starts N-fast, including when both orders tie.
        orders = constraints["synthesis_space"].get("grid_orders", ["N"])
        if "pre_shuffle" in ir:
            # A matched control preserves its parent's workgroup traversal.
            orders = ["M" if ir["m_fast"] else "N"]
        fast, report = scan(dict(ir, m_fast=False), problem, profile, orders)
        if fast != ir["m_fast"] or a.get("traversal") != report:
            raise ValueError("网格遍历与实际访问流量不一致")
    elif "traversal" in a:
        raise ValueError("非峰值 Product 不应声明网格遍历")
    if (
        "conservative_service" in a
        and a["conservative_service"].get("control_policy") != CONTROL_POLICY
    ):
        raise ValueError("缺少保守等待与屏障控制假设")
