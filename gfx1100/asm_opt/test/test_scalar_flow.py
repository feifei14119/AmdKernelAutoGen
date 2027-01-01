import pytest
from asm_opt.core import digest, Edge
from asm_opt.depctr import MODE2, DRAIN
from asm_opt.frontend import parse
from asm_opt.micro import scalar_flow as f

S = "s_add_u32 s10, s1, s2"
T = "s_addc_u32 s11, s3, 0"
A = "v_add_nc_u32 v3, v4, v5"
B = "v_mul_f32 v6, v4, v5"
G = "global_load_b32 v12, v7, s[10:11]"
W = "s_waitcnt lgkmcnt(0)"


def setup(*ops):
    p = parse("\n".join([MODE2, *ops, "s_endpgm"]))
    ids = list(range(1, len(p.code) - 1))
    return p, [dict(positions=ids)], dict(allowed=set(ids), scopes=[ids])


def test_order_and_binding():
    p, loops, kw = setup(A, B, DRAIN, S, T, G)
    results = list(f.variants(p, loops, **kw))
    assert results
    for _, q, proof in results:
        assert f.replay(p, loops, proof, **kw) == q
        order = proof["order"]
        assert order.index(4) < order.index(5) < order.index(6)
    for body in ([1, 2, 3, 5, 4, 6], [1, 2, 3, 4, 6, 5], [2, 1, 4, 5, 3, 6]):
        with pytest.raises(ValueError):
            f.replay(p, loops, dict(parent=digest(p.source), order=[0, *body, 7]), **kw)
    proof = dict(parent=digest(p.source), order=[0, 4, 1, 2, 3, 5, 6, 7])
    f.replay(p, loops, proof, **kw)
    with pytest.raises(ValueError):
        f.replay(p, loops, proof, **kw, extra=[Edge(2, 4, "Semantic", "hard")])
    with pytest.raises(ValueError):
        f.replay(p, loops, proof, **dict(kw, scopes=[[1, 2], [3, 4, 5, 6]]))
    with pytest.raises(ValueError):
        f.replay(p, [dict(positions=[1, 2]), dict(positions=[3, 4, 5, 6])], proof, **kw)


def test_smem_pending_and_opaque():
    for first in ["s_load_b32 s1, s[6:7], 0", "s_buffer_load_b32 s1, s[4:7], 0"]:
        p, loops, kw = setup(first, W, S, A)
        with pytest.raises(ValueError):
            f.replay(
                p, loops, dict(parent=digest(p.source), order=[0, 1, 3, 2, 4, 5]), **kw
            )
    p, loops, kw = setup(A, W, S, T)
    f.replay(p, loops, dict(parent=digest(p.source), order=[0, 1, 3, 2, 4, 5]), **kw)
