"""Bounded Flat preflight before the immutable baseline checkpoint.

Simulation can suggest one extra experiment. Never remove an original
representative, import outside evidence or waive normal device validation.
"""

from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory

from asm_opt.core import read, require, save, sha


def preview(plan, data, symbol, cfg, profile):
    from S3_asm.generate import admit
    from S3_asm.lower import emit
    from asm_opt_plugin.online_space import Space
    from gpu_sim.fast import resource_floor

    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        emit(admit(plan, data, symbol), folder / "asm/kernels")
        space = Space(plan, data, folder, symbol, profile, cfg)
        timing = space.timing
        if (not timing or not space.paths or space.launch_waves > profile["simds_per_wgp"]
                or any(steps != timing.period for _, _, steps in space.paths)):
            return dict(symbol=symbol, status="insufficient_scope")
        floors = [resource_floor([ops[i] for i in ids], steps)
                  for ids, ops, steps in space.paths]
        return dict(symbol=symbol, status="reduced_model", target=timing.target_ii,
                    ports=[f["ports"] for f in floors],
                    ratios=[f["period"] / timing.target_ii for f in floors])


def structural(evidence, margin):
    """Only a consistent shortfall on every path merits a return to Design."""
    if not evidence or any(not x.get("ratios") for x in evidence):
        return None
    ratio = min(v for x in evidence for v in x["ratios"])
    return ratio if ratio > 1 + margin else None


def preflight(plan, data, profile, preset, overrides):
    from S3_asm.generate import Unsupported
    from S5_isaOpt.online import configuration
    from scheduler import replan

    queue = data["validation_order"]
    if (not profile or data["validation"]["policy"] != "portfolio"
            or not data["automatic"]["coverage"].get("peak_only")
            or data["validation"]["nominal_ties"] <= len(queue)):
        return data
    cfg = configuration(preset, len(queue), overrides)
    policy = read(preset).get("design_feedback")
    if not cfg.get("periodic_seeds") or not policy:
        return data
    require(isinstance(policy, dict) and set(policy) == {"margin", "trials"}
            and type(policy["margin"]) in (float, int) and 0 < policy["margin"] <= 1
            and type(policy["trials"]) is int and policy["trials"] > 0,
            "invalid Design feedback budget")
    # Keep full first-pass access under the original absolute ceilings.
    if min(cfg["max_gpu"], cfg["max_fast"]) < (len(queue) + 1) * (
        cfg["periodic_seeds"] + cfg["batches"][0]
    ):
        return data
    margin = policy["margin"]
    evidence = []
    decision = dict(source=sha(plan), budget=policy, scope="Flat reduced model SCLK/TileK",
                    original=evidence, attempts=[], added=None)
    receipt = plan.with_suffix(".preflight.json")
    for symbol in queue:
        evidence.append(preview(plan, data, symbol, cfg, profile))
        if structural(evidence, margin) is None:
            decision["reason"] = "not_unanimous_or_unknown"
            save(receipt, decision)
            return data
    limit = structural(evidence, margin)
    best = None
    with TemporaryDirectory() as tmp:
        probe = Path(tmp) / "plan.json"
        for symbol in islice(replan.alternatives(plan, data), policy["trials"]):
            new = replan.extend(plan, data, symbol)
            replan.write(new, probe, [symbol])
            try:
                info = preview(probe, new, symbol, cfg, profile)
            except Unsupported as exc:
                info = dict(symbol=symbol, status="unsupported", reason=str(exc))
            decision["attempts"].append(info)
            if info.get("ratios") and max(info["ratios"]) < limit:
                best, limit = new, max(info["ratios"])
                decision["added"] = symbol
    if best is None:
        decision["reason"] = "no_lower_pressure_peer"
        save(receipt, decision)
        return data
    from import_reports import rebuild
    configuration(preset, len(queue) + 1, overrides)
    decision["reason"] = "lower_pressure_peer"
    plan.with_suffix(".initial.json").write_bytes(plan.read_bytes())
    best["automatic"]["preflight"] = decision
    replan.write(best, plan, best["validation_order"])
    rebuild(plan, plan, best)
    save(receipt, decision)
    return best
