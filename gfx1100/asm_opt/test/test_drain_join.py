import pytest
from asm_opt.analysis import dependencies
from asm_opt.depctr import MODE2, DRAIN, validate
from asm_opt.frontend import parse
from asm_opt.micro import depctr, release
from asm_opt.micro.domain import Domain
from asm_opt.micro.proof import certify


def fixture(body, groups=()):
    p = parse("\n".join([MODE2, *body, "s_waitcnt lgkmcnt(0)", "s_endpgm"]))
    ids = list(range(1, len(p.code) - 1))
    return Domain(p, dependencies(p), ids, [ids], groups), [dict(positions=ids)]


A = "v_add_f32 v20, v0, v10"
B = "v_mul_f32 v21, v8, v11"
X = "ds_load_b32 v0, v50"
Y = "ds_load_b32 v8, v50"
M = "v_wmma_f32_16x16x16_f16 v[64:71], v[0:7], v[32:39], v[64:71]"
N = "v_wmma_f32_16x16x16_f16 v[72:79], v[8:15], v[32:39], v[72:79]"


@pytest.mark.parametrize("a,b", [(A, B), (M, N)])
@pytest.mark.parametrize("fences", [[], ["s_waitcnt vmcnt(0)", "s_barrier"]])
def test_coalesce(a, b, fences):
    d, loops = fixture([a, DRAIN, X, *fences, b, DRAIN, Y])
    seq, = release.layouts(d, loops, d.ids)
    certify(d.p, d.graph, seq, {}, d.allowed, 2, d.scopes)
    q = parse(d.p.render(seq, flat=True))
    row, = depctr.variants(q, loops, joins=release.frontiers(d, loops, seq))
    tag, child, proof = row
    assert tag.startswith("depctr_join_")
    mapped, fixes = depctr.binary_order(seq, proof)
    assert not fixes
    assert [x.text for x in child.code] == [d.p.code[j].text for j in mapped]
    assert [x.text for x in child.code[1:]] == [
        a, b, DRAIN, X, *fences, DRAIN, Y, "s_waitcnt lgkmcnt(0)", "s_endpgm"
    ]
    validate(child, mandatory=True)


def test_dependency_and_scope():
    blocked, loops = fixture([A, DRAIN, X, "s_waitcnt lgkmcnt(0)", B.replace("v11", "v0"), DRAIN, Y])
    assert not list(release.layouts(blocked, loops, blocked.ids))
    hard, loops = fixture([A, DRAIN, X, B, DRAIN, Y], [dict(id="edge", instructions=[3, 4])])
    assert not list(release.layouts(hard, loops, hard.ids))
    d, loops = fixture([A, DRAIN, X, B, DRAIN, Y])
    cut = [*loops, dict(positions=[4, 5, 6])]
    assert not list(release.layouts(d, cut, d.ids))
    assert not list(depctr.variants(d.p, loops, joins=[(2, [4])]))
    # The special join never sinks a drain across a request.
    assert not list(depctr.variants(d.p, loops, joins=[(2, [3])]))


def test_chain_and_asymmetric_repeats():
    body = [A, DRAIN, X, "v_mov_b32 v11, v50", B, DRAIN, Y]
    d, loops = fixture(body)
    seq, = release.layouts(d, loops, d.ids)
    assert seq[3:6] == [4, 5, 3]
    certify(d.p, d.graph, seq, {}, d.allowed, 2, d.scopes)
    q = parse(d.p.render(seq, flat=True))
    _, child, proof = next(depctr.variants(q, loops, joins=release.frontiers(d, loops, seq)))
    assert proof["depctr"]["moves"] == {"2": 4}
    assert child.code[4].text == DRAIN


def test_blocked_reader_does_not_hide_independent_reader():
    # The third reader must wait for X. It stays after the fence, and its
    # own drain still guards the following overwrite.
    blocked = "v_mul_f32 v22, v12, v0"
    z = "ds_load_b32 v12, v50"
    d, loops = fixture([A, DRAIN, X, "s_waitcnt lgkmcnt(0)", blocked, B, DRAIN, Y, z])
    seq, = release.layouts(d, loops, d.ids)
    certify(d.p, d.graph, seq, {}, d.allowed, 2, d.scopes)
    q = parse(d.p.render(seq, flat=True))
    _, child, _ = next(depctr.variants(q, loops, joins=release.frontiers(d, loops, seq)))
    assert [x.text for x in child.code[1:7]] == [
        A, B, DRAIN, X, "s_waitcnt lgkmcnt(0)", blocked,
    ]
    validate(child, mandatory=True)


def test_join_rejects_barrier_and_path_cut():
    d, loops = fixture([A, DRAIN, "s_barrier", B, X, DRAIN, Y])
    assert not list(depctr.variants(d.p, loops, joins=[(2, [4])]))
    d, loops = fixture([A, DRAIN, B, X, DRAIN, Y])
    assert not list(depctr.variants(d.p, loops + [dict(positions=[3, 4])], joins=[(2, [3])]))
    assert not list(release.layouts(d, loops, d.ids, limit=0))


def test_no_cross_scope_join():
    d, loops = fixture([A, DRAIN, B, X, DRAIN, Y])
    split = Domain(d.p, d.graph, d.allowed, [[1, 2], [3, 4, 5, 6, 7]])
    assert not list(release.frontiers(split, loops, split.ids))


def test_combined_waits_and_independent_subsets():
    c, z = "v_add_f32 v22, v12, v30", "ds_load_b32 v12, v50"
    d, loops = fixture([A, DRAIN, X, B, DRAIN, Y, c, DRAIN, z])
    seq = next(release.layouts(d, loops, d.ids))
    certify(d.p, d.graph, seq, {}, d.allowed, 2, d.scopes)
    q = parse(d.p.render(seq, flat=True))
    variants = list(depctr.variants(q, loops, joins=release.frontiers(d, loops, seq)))
    assert [len(proof["depctr"]["moves"]) for _, _, proof in variants] == [2, 1, 1]
    for _, child, proof in variants:
        mapped, fixes = depctr.binary_order(seq, proof)
        assert not fixes
        assert [x.text for x in child.code] == [d.p.code[i].text for i in mapped]
        validate(child, mandatory=True)


@pytest.mark.parametrize("fence", [
    "v_cmpx_eq_f32 vcc_lo, v2, v3",
    "v_unknown v60, v61",
])
def test_no_wait_across_opaque_register_operations(fence):
    d, loops = fixture([A, DRAIN, fence, B, X, DRAIN, Y])
    assert not list(depctr.variants(d.p, loops, joins=[(2, [4])]))
    for _, _, proof in depctr.variants(d.p, loops):
        assert proof["depctr"]["moves"].get("2", 2) < 3
