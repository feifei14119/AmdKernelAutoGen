"""Physical generation costs must survive packet splitting and replay."""

from types import SimpleNamespace

import pytest

from operand_profile import GLOBAL_POLICY, compress, stride_steps
from scheduler.model import nodes, totals
from scheduler.panel_calendar import expand
from scheduler.service_schedule import construct, verify


def test_minimum_scalar_steps_at_capacity():
    # An incomplete panel may not be translated. All nonzero owner
    # counts on the other side must advance a whole number of rows.
    hw = dict(global_addressing=GLOBAL_POLICY, vgpr_limit=256)
    ir = dict(rings={"A": {}, "B": {}}, block_mnk=[144, 81, 64])
    for shortfall in range(0, 10):
        r = compress(ir, hw, 230 + shortfall, 26, 8, 128)
        if shortfall in (0, 9):
            assert not r
            continue
        assert set(r["global_periods"]) == {"A"}
        owners = r["global_periods"]["A"]
        assert owners <= 9 - shortfall
        assert r["global_saved"] == 9 - owners
        assert r["global_scalar_ops"] == min(
            2 * (8 // k) for k in range(1, 10 - shortfall)
        )


@pytest.mark.parametrize("waves", [4, 8, 12])
@pytest.mark.parametrize("period", [1, 2, 3, 4, 5, 6])
@pytest.mark.parametrize("mode", ["whole-pack", "bounded-factor", "single-pack"])
def test_shift_boundaries_preserve_load_and_scalar_costs(waves, period, mode):
    slots = waves // 4
    count = 12 * slots
    step = dict(
        op="global_load",
        operand="A",
        id=["load", 0, 0],
        after=[],
        access=dict(
            scope="tg", k_elements=64, width_B=16, payload_B=12 * waves * 32 * 16
        ),
    )
    ir = dict(
        resources=dict(operand_layout=dict(global_periods={"A": period})),
        tiles_per_round=1,
        sub_k=16,
        waves_per_tg=waves,
        phases=dict(coreloop=[step]),
    )
    ctx = SimpleNamespace(
        ir=ir,
        slots=slots,
        timing=lambda _: SimpleNamespace(
            count=count, issue_gap=1, latency=20, services=[("memory", 1.5)]
        ),
    )
    group = nodes([step], ctx)
    split = expand(ir, group, slots, f"{mode}-transfers-v1")
    assert totals(group) == totals(split)
    assert sum(x.count for x in split) == count
    assert sum(x.span for x in split) == count + 2 * slots * len(
        range(period, 12, period)
    )
    assert totals(split)["memory"] == count * 1.5
    pos = 0
    for x in split:
        assert x.request_delay == (2 * slots if pos and pos % period == 0 else 0)
        assert x.ready >= x.span + 19
        pos += x.count // slots
    proof = construct(split, 1, 512, ordered=True)
    verify(split, 1, 512, proof, ordered=True)
    for i, x in enumerate(split):
        if x.request_delay:
            proof["services"][i]["memory"] = proof["starts"][i]
            with pytest.raises(ValueError):
                verify(split, 1, 512, proof, ordered=True)
            break


def test_stride_count_bounds():
    for args in [(0, 0, 1), (1, -1, 4), (1, 2, 2)]:
        with pytest.raises(ValueError):
            stride_steps(*args)
