"""Movement pressure must respect the same cadence across equivalent unrolls."""

import pytest
from scheduler.model import Node, transfer_metrics, phase_labels
from scheduler.constraints import Period


@pytest.mark.parametrize("batch", [2, 3, 4, 5, 7])
def test_idle_phases_cannot_absorb_demand_at_fixed_cadence(batch):
    groups = []
    phases = {}
    for q in range(batch):
        # Identical work in every phase, but disjoint resource pressure.
        key = ("get", q + batch, 0)
        phases[key] = q
        groups.append(Node(key, "global_load", 1, {}, 1, 1, 0, {"发射": 1}))
        for j in range(3):
            key = ("local", q, j)
            phases[key] = q
            groups.append(
                Node(key, "ds_read", 1, {}, 1, 1, 0, {"发射": 1} if q == 1 else {})
            )
    bound = {"services": {"计算": 16 * batch}, "cycles": 16 * batch}
    new = transfer_metrics(groups, batch, 1, bound, phases=phases)
    assert new["transfer_cycles"] == pytest.approx(4 * batch)
    assert new["transfer_pressure"] == pytest.approx(0.25)
    old = transfer_metrics(groups, batch, 1, bound)
    assert old["transfer_cycles"] < new["transfer_cycles"]


def test_phase_of_prefetch_is_not_target_modulo_unit():
    ir = dict(
        tiles_per_round=2,
        phases=dict(
            coreloop=[
                dict(id=(tag, q, 0))
                for tag, q in (("begin", 0), ("load", 3), ("begin", 1), ("load", 4))
            ]
        ),
    )
    phases = phase_labels(ir)
    assert phases["load", 3, 0][0] == 0 and phases["load", 4, 0][0] == 1
    with pytest.raises(ValueError):
        Period([1, 1], [], {}, phases=(2, [0, 0]))


def test_cross_phase_latency_still_overlaps():
    solver = Period([1, 1], [(0, 1, 7, 0)], {}, phases=(2, [0, 1]))
    assert solver.minimum(0) == pytest.approx(8)
    early, late = solver.limits(8, windows=True)
    assert early == [0, 7] and late == [0, 7]
