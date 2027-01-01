from itertools import permutations, product
from asm_opt.weave import balanced, extensions
from asm_opt.space import Space
from asm_opt.analysis import dependencies
from asm_opt.frontend import parse
from asm_opt.scheduler import spacing_candidates
from asm_opt.micro.domain import Domain
from asm_opt.micro.positions import proposals
from asm_opt.micro.editor import ScheduleEditor


def test_all_small_forward_graphs():
    for masks in product(*(range(1 << i) for i in range(5))):
        view = Space(masks)
        expected = {order for order in permutations(range(5))
                    if all(not masks[i] >> j & 1
                           for n,i in enumerate(order) for j in order[n+1:])}
        assert set(map(tuple,extensions(view))) == expected
        for parent in [range(5), max(expected)]:
            results = list(balanced(view, "ABCDE", parent))
            assert results == list(balanced(view, "EDCAB", parent))
            assert all(tuple(seq) in expected for seq in results)


def test_atomic_and_three_streams():
    view = Space([0,0,0,0,0,0], [dict(id="atomic", instructions=[1,2], ordering="atomic")])
    result = list(balanced(view, "AAABBC", range(6)))
    assert result and all(view.legal(seq) for seq in result)
    p = parse("\n".join([f"s_mov_b32 s{i}, 1" for i in range(4,7)] +
                        [f"v_mov_b32 v{i}, 1" for i in range(5,8)] +
                        [f"ds_load_b32 v{i}, v0" for i in range(10,13)]))
    d = Domain(p, dependencies(p), range(9), [list(range(9))])
    target = [0,3,6,1,4,7,2,5,8]
    parent = dict(id="control", order=d.ids)
    rows = list(proposals(d,[parent],[],42,1000,[]))
    assert any(seq == target for _,seq,*_ in rows)
    for _,seq,_,action,_ in rows:
        assert list(ScheduleEditor(d).apply(action["edits"])) == seq
    assert any(actions[0]["order"] == target for _,actions in spacing_candidates(p, d.graph))


def test_keep_old_spacing_orders():
    p = parse("\n".join(["v_wmma_f32_16x16x16_f16 v[16:23], v[0:7], v[8:15], v[16:23]"]*4 +
                        [f"v_mov_b32 v{i}, 1" for i in range(40,57)]))
    orders = [a[0]["order"] for _,a in spacing_candidates(p, dependencies(p))]
    for stride in range(1,17):
        fill = list(range(4,21))
        expected = [i for j in range(4) for i in (j,*fill[j*stride:(j+1)*stride])]
        assert expected + fill[4*stride:] in orders
