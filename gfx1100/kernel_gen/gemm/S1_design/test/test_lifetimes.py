from scheduler.lifetimes import analyze, priority
import pytest


def example(depth):
    return dict(
        tiles_per_round=1,
        sub_k=16,
        block_mnk=[16, 16, 16],
        wave_repeat_mn=[1, 1],
        fragment_sets=depth,
        problem=dict(dtype="fp16"),
        vgpr_thread_groups=[dict(vgpr_per_slot=dict(V_D=8))],
        resources=dict(vgpr_est=48, vgpr_slot_allocation=40),
        phases=dict(
            coreloop=[
                dict(
                    op="global_load", operand="A", access_scope="wave", id=["a", 1, 0]
                ),
                dict(op="ds_read", operand="B", id=["b", 1, 0]),
                dict(op="wmma", id=["c", 0, 0], acc_range=[0, 1]),
            ]
        ),
    )


def test_wrap_and_boundaries():
    ir = example(2)
    result = analyze(ir, 64)
    assert (
        result["peak"] == 40
        and result["min_gap"] == 1
        and result["spare_fragments"] == 2
    )
    ir["phases"]["prologue"] = [{}]
    ir["phases"]["epilogue"] = [{}]
    assert analyze(ir, 64) == result
    assert priority(analyze(ir, 72)) < priority(result)


def test_collision_and_pressure():
    with pytest.raises(ValueError, match="reuse conflict"):
        analyze(example(1), 64)
    ir = example(2)
    ir["resources"]["vgpr_slot_allocation"] = 39
    with pytest.raises(ValueError, match="live peak"):
        analyze(ir, 64)
