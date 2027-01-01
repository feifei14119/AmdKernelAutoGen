import pytest
from asm_opt.contract import ScheduleContract
from asm_opt.frontend import parse


def test_stable_values_without_assuming_operation_order():
    p = parse("v_mov_b32 v1, v0\nv_mov_b32 v2, v0\nv_mov_b32 v3, v1\ns_endpgm\n")
    state = ScheduleContract(frozenset(range(3)), ((0,1,2),), (),
                             (dict(instructions=[0,1],strength="soft"),), ()).initial(p)
    state.verify_permutation([1,0,2,3])
    with pytest.raises(ValueError, match="version drift"):
        state.verify_permutation([2,1,0,3])
    with pytest.raises(ValueError, match="scope"):
        ScheduleContract(frozenset(), ((0,1),(1,2)), (), (), ()).initial(p)


def test_resource_slots_retain_dependencies_and_atomicity():
    from asm_opt.space import Space
    from asm_opt.weave import slot_layouts
    from itertools import product
    from types import SimpleNamespace
    code = [SimpleNamespace(reads=[i], writes=[i+1]) for i in range(5)]
    covered = set()
    for masks in product(*(range(1 << i) for i in range(5))):
        for groups in ((), (dict(id="a", instructions=[1,2], ordering="atomic"),)):
            v = Space(masks, groups)
            for order in slot_layouts(v, code, "xxxyy", range(5)):
                assert v.legal(order)
                covered.add(tuple(order))
    assert len(covered) > 2


def test_child_rebuilds_real_register_definitions_and_keeps_ids():
    from asm_opt.micro.coordinates import Frame
    original = parse("v_mov_b32 v2, v0\nv_mov_b32 v3, v2\ns_endpgm\n")
    child = parse("v_mov_b32 v4, v0\nv_mov_b32 v3, v4\ns_endpgm\n")
    state = ScheduleContract(frozenset({0,1}), ((0,1),), (), (), ()).initial(original)
    projected = state.project(child, Frame.initial(3), ())
    assert projected.values != state.values
    assert projected.graph is not state.graph
    with pytest.raises(ValueError, match="identity drift"):
        state.project(child, Frame((1,1,2), (0,1,2)), ())
