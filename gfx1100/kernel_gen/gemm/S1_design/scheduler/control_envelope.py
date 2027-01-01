"""Secondary pressure test for phase-local scalar address and loop control."""

from dataclasses import replace
from math import isclose
from gemm_ops import OperationContext
from .model import Node, nodes, phase_labels

# Scalar issue sensitivity only. These are counts for guarded indexing,
# modulo advance and a 64-bit base, not measured hardware latencies.
GUARDED_ADDRESS = 2 + 4 + 1 + 2
LOOP_EXIT = 3 + 1 + 2

POLICY = "phase-local-scalar-budget-v1"
ADDRESS = "address_setup"
ADVANCE = "phase_exit"
MARKERS = (ADDRESS, ADVANCE)


REFERENCE = "reference"
BY_USE = "target-tile-and-slice"
REVERSE_TIES = "target-tile-and-slice-reverse-ties"


def leases(ops, order):
    """One scalar address per consecutive run. Preserve all request groups."""
    runs = []
    previous = None
    for node, side in ops:
        if node.op != "global_load":
            continue
        token = side, node.key[1]
        if token != previous:
            runs.append([])
            previous = token
        runs[-1].append(node.key)
    ranked = list(enumerate(runs, 1))
    if order in (BY_USE, REVERSE_TIES):
        # Equal target times alone impose no order across distinct bases.
        if order == REVERSE_TIES:
            ranked.reverse()
        ranked.sort(key=lambda pair: min(k[1:] for k in pair[1]))
    elif order != REFERENCE:
        raise ValueError("unknown scalar address order")
    deps = {}
    owner = {}
    prior = {}
    for index, run in ranked:
        deps[index] = prior
        owner.update((key, index) for key in run)
        prior = dict.fromkeys(run, True)
    return owner, deps


def augment(ir, group, slots, order=REFERENCE):
    """Serial dynamic base lifetime, one control tail for each physical tile."""
    unit = ir["tiles_per_round"]
    labels = phase_labels(ir)
    phases = [[] for _ in range(unit)]
    shifted = []
    for x in group:
        a, q, b = x.key
        key = x.key
        if key not in labels:
            # Leading waits on the preceding period are shifted by reserve_controls.
            if x.op not in ("wait_lds", "wait_vmem") or (a, q - unit, b) not in labels:
                raise ValueError("unknown phase operation")
            shifted.append(replace(x, after={**x.after, (ADVANCE, unit - 1, 0): True}))
        else:
            phase, side = labels[key]
            phases[phase].append((x, side))

    def scalar(kind, q, index, count, deps):
        size = count * slots
        return Node((kind, q, index), kind, size, deps, size, size, 0, {"发射": size})

    result = []
    for phase, ops in enumerate(phases):
        incoming = {(ADVANCE, phase - 1, 0): True}
        tail = {}
        owners, dependencies = leases(ops, order)
        issued = set()
        for node, side in ops:
            after = {**node.after, **incoming}
            if node.op == "global_load":
                serial = owners[node.key]
                if serial not in issued:
                    result.append(
                        scalar(
                            ADDRESS,
                            phase,
                            serial,
                            GUARDED_ADDRESS,
                            {**incoming, **dependencies[serial]},
                        )
                    )
                    issued.add(serial)
                after[ADDRESS, phase, serial] = True
            result.append(replace(node, after=after))
            tail[node.key] = True
        result.append(scalar(ADVANCE, phase, 0, LOOP_EXIT, tail))
    return result + shifted


def controlled(ir, problem, hw, order=REFERENCE):
    from .service_schedule import reserve_controls

    ctx = OperationContext(ir, problem, dict(hw, war_release="full_group"))
    group = nodes(ir["phases"]["coreloop"], ctx)
    timed = reserve_controls(group, ir["tiles_per_round"], ctx.slots)
    return augment(ir, timed, ctx.slots, order), ctx.slots


def replay(ir, problem, hw, period, proof, *, nominal=False):
    from .locality import CASES, scenario
    from .panel_calendar import expand
    from .service_schedule import verify

    if proof.get("policy") != POLICY:
        raise ValueError("unknown scalar issue policy")
    profiles = (hw,) if nominal else (hw, *(scenario(hw, k) for k in CASES))
    for profile in profiles:
        group, slots = controlled(
            ir, problem, profile, proof.get("address_order", REFERENCE)
        )
        if "panel_policy" in proof:
            group = expand(ir, group, slots, proof["panel_policy"])
            if not group:
                raise ValueError("invalid phase panel policy")
        verify(group, ir["tiles_per_round"], period, proof, ordered=True)

    if "counter_calendar" in proof:
        from .counter_calendar import replay as replay_counters

        replay_counters(
            ir, problem, hw, proof, proof["counter_calendar"], nominal=nominal
        )


def audit(ir, problem, hw, period, assessment):
    """Try the simultaneous no-sharing case, then check all four calendars."""
    from .locality import CASES

    if any(not isclose(assessment[k]["cycles"], period, rel_tol=1e-9) for k in CASES):
        return dict(policy=POLICY, status="not_attempted", stage="longer_period")
    return construct_control(ir, problem, hw, period, nominal=False)


def construct_control(ir, problem, hw, period, *, nominal):
    """Retry under one stated set of locality assumptions."""
    from .locality import scenario
    from .service_schedule import panel_options

    stress = hw if nominal else scenario(hw, "separate_both")
    fallback = None
    signatures = set()
    failures = {}
    for order in (REFERENCE, BY_USE, REVERSE_TIES):
        group, slots = controlled(ir, problem, stress, order)
        signature = tuple((x.key, frozenset(x.after)) for x in group if x.op == ADDRESS)
        if signature in signatures:
            continue
        signatures.add(signature)
        for result, _ in panel_options(ir, group, period, slots, True):
            proof = dict(result, policy=POLICY, address_order=order)
            if proof["status"] == "constructed":
                try:
                    replay(ir, problem, hw, period, proof, nominal=nominal)
                except ValueError:
                    proof = dict(
                        policy=POLICY,
                        status="unresolved",
                        stage="cross_scenario",
                        address_order=order,
                    )
                else:
                    if not hw.get("counter_envelope"):
                        return proof
                    from .counter_calendar import audit as audit_counters

                    counters = audit_counters(ir, problem, hw, proof, nominal=nominal)
                    proof["counter_calendar"] = counters
                    if counters["status"] == "constructed":
                        return proof
                    if fallback is None:
                        fallback = proof
                    continue
            failures[order] = proof["stage"]
    if fallback is not None:
        return fallback
    return dict(
        policy=POLICY, status="unresolved", stage=failures[REFERENCE], attempts=failures
    )
