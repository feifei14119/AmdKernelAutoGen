import pytest
from asm_opt.test.test_bundle import G, H, A, B, W, L, P, Q
from asm_opt.actions.bundles import variants
from asm_opt.actions.continuation import coordinates
from S5_isaOpt.test.test_drain_join import synthetic


def test_cold_request_parent_then_queue_rebuild():
    space = synthetic([G, H, A, B, W, L, P, Q])
    name, = variants(space, space.ids, 'asm')
    children = list(space.after_release(space.ids, name))
    assert len(children) >= 2
    for key in [name, *children]:
        spec = dict(family=key, order=space.ids)
        child, proof = space.prove(spec)
        cold = synthetic([G, H, A, B, W, L, P, Q])
        assert cold.prove(spec) == (child, proof)
        frame = coordinates(space.ids, proof)
        frame.verify(child, cold.controls[key][2], cold.loops, cold.scopes)
        assert [x.text for x in child.code[4:8]] == [G, A, H, B]
    with pytest.raises(ValueError):
        list(variants(space, space.ids, name))
    with pytest.raises(ValueError):
        list(variants(space, space.ids[::-1], 'asm'))


def test_request_coordinates_after_parent_insert():
    base = dict(guards=[1])
    record = dict(prefix_proof=base, bundle=dict(order=[0, 1, 3, 2]))
    frame = coordinates([0, 1, 2], record)
    assert frame.source == (0, None, 2, 1)
    assert frame.owner == (0, 1, 1, 2)
    with pytest.raises(ValueError):
        coordinates([0, 1, 2], dict(record, witness=dict(inserted=[])))
