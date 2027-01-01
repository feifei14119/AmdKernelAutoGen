import pytest
from asm_opt.analysis import dependencies
from asm_opt.depctr import MODE2, DRAIN
from asm_opt.frontend import parse
from asm_opt.micro.domain import Domain
from asm_opt.micro.proof import certify
from asm_opt.micro.refill import propose, validate_order


def fixture(body):
    p = parse("\n".join([MODE2, *body, "s_waitcnt lgkmcnt(0)", "s_endpgm"]))
    ids = list(range(1, len(body) + 1))
    return Domain(p, dependencies(p), ids, [ids], wait_level=2), [dict(positions=ids)]


A = "v_add_f32 v40, v0, v30"
B = "v_mul_f32 v41, v1, v31"
X = "ds_load_b32 v0, v60"
Y = "ds_load_b32 v8, v60"


@pytest.mark.parametrize("x", [X, "global_load_b32 v0, v60, s[2:3]"])
def test_early_refill(x):
    d, paths = fixture([A, B, DRAIN, x, Y])
    trials = list(propose(d, paths))
    assert len(trials) >= 2
    for _, order in trials:
        assert order[1] == 1 and order[2] == 3
        with pytest.raises(ValueError):
            certify(d.p, d.graph, order, {}, d.allowed, 2, d.scopes)
        certify(d.p, d.graph, order, {}, d.allowed, 2, d.scopes, refill_paths=paths)


def test_overwrite_and_cuts():
    d, paths = fixture([B, A, DRAIN, X])
    assert not list(propose(d, paths))
    with pytest.raises(ValueError):
        validate_order(d.p, [0, 1, 3, 2, 4, 5, 6], paths)
    d, paths = fixture([A, B, DRAIN, X])
    cut = paths + [dict(positions=[3, 4])]
    assert not list(propose(d, cut))
    with pytest.raises(ValueError):
        validate_order(d.p, [0, 1, 3, 4, 2, 5, 6], cut)


def test_block_local_repair_only():
    d, paths = fixture([A, B, DRAIN, X, "s_waitcnt vmcnt(0)", "ds_load_b32 v1, v60"])
    name, order = next(propose(d, paths))
    assert order[1:5] == [1, 3, 4, 2]
    with pytest.raises(ValueError, match="guard outside edited scope"):
        certify(
            d.p,
            d.graph,
            order,
            {},
            set(range(1, 5)),
            2,
            [list(range(1, 5))],
            refill_paths=paths,
        )
    proof = certify(d.p, d.graph, order, {}, d.allowed, 2, d.scopes, refill_paths=paths)
    assert proof["guards"] == [5]
    child, guards = validate_order(d.p, order, paths, repair=True)
    assert guards == [5] and child.code[5].text == DRAIN


def test_unknown_memory_modifier():
    d, paths = fixture([A, B, DRAIN, X + " gds"])
    assert not list(propose(d, paths))
    with pytest.raises(ValueError):
        validate_order(d.p, [0, 1, 3, 4, 2, 5, 6], paths)


def test_prune_guards_and_continue():
    from asm_opt.micro.refill import neighbors

    wait = "s_waitcnt lgkmcnt(0)"
    d, paths = fixture(
        [A, B, DRAIN, X, wait, "ds_load_b32 v1, v60", wait, A, B, DRAIN, X, wait]
    )
    _, order = next(propose(d, paths))
    child, guards = validate_order(d.p, order, paths, repair=True)
    assert guards == [5]
    steps = list(neighbors(d, paths, order))
    assert len(steps) == 2
    for name, seq in steps:
        assert sum(i != j for i, j in zip(seq, order)) == 2
        certify(d.p, d.graph, seq, {}, d.allowed, 2, d.scopes, refill_paths=paths)


def test_disjoint_reorder_and_drain():
    from asm_opt.micro.refill import compose

    d, paths = fixture([A, Y, "s_waitcnt lgkmcnt(0)", B, DRAIN, X])
    layout = d.ids.copy()
    layout[1:3] = [2, 1]
    trials = list(compose(d, paths, [("trial", layout)]))
    assert trials
    for _, order in trials:
        assert order[1:3] == [2, 1] and order[4] == 5
        certify(d.p, d.graph, order, {}, d.allowed, 2, d.scopes, refill_paths=paths)
    assert not list(compose(d, paths, [("identity", d.ids)]))
