import pytest

from asm_opt.analysis import dependencies
from asm_opt.bursts import permutations, remap_loops, variants
from asm_opt.frontend import parse
from asm_opt.micro.proof import certify


def load(i):
    return f"global_load_b32 v{i}, v0, s[2:3]"


def path(n):
    return [dict(name="cycle", period=2, positions=list(range(n)))]


def test_hints():
    src = "cycle:\n"+"\n".join(map(load, range(1, 66))) + """
s_waitcnt vmcnt(2)
s_branch cycle
.amdgpu_metadata
---
a:
  - b
...
.end_amdgpu_metadata
"""
    p = parse(src)
    loops = path(67)
    rows = list(variants(p, loops))
    assert len(rows) == 4
    _, raw, proof = rows[0]
    assert proof["clauses"] == [dict(start=0, count=63), dict(start=63, count=2)]
    assert raw.endswith("a:\n  - b\n...\n.end_amdgpu_metadata\n")
    assert loops == path(67) and remap_loops(loops, proof) == path(69)
    q = parse(raw)
    assert q.labels["cycle"] == 0 and q.code[67].text == "s_waitcnt vmcnt(2)"
    assert all(x.fixed for x in q.code[:67])
    assert not list(variants(q, path(69)))
    assert not list(permutations(q, dependencies(q), set(range(69)), path(69)))
    with pytest.raises(ValueError):
        remap_loops(path(64), proof)


def test_dynamic_paths():
    p = parse("\n".join(map(load, range(1, 7))))
    loops = [dict(positions=[0, 1, 2, 3, 4, 5]*2), dict(positions=[2, 3])]
    _, _, proof = next(variants(p, loops))
    assert [x["start"] for x in proof["clauses"]] == [0, 2, 4]
    assert remap_loops(loops, proof) == [
        dict(positions=list(range(9))*2), dict(positions=[3, 4, 5])
    ]


@pytest.mark.parametrize("sep", [
    "L:", ".p2align 4", "s_waitcnt vmcnt(1)", "s_barrier", "s_nop 0", "s_branch L",
])
def test_boundaries(sep):
    p = parse(f"{load(1)}\n{sep}\n{load(2)}")
    assert not list(variants(p, path(len(p.code))))
    with pytest.raises(ValueError):
        parse("s_clause 1\n"+p.source)


@pytest.mark.parametrize("second", [load(1), load(2)+" glc", load(2).replace("v0", "v1"), load(0)])
def test_incompatible(second):
    p = parse(f"{load(1)}\n{second}")
    assert not list(variants(p, path(2)))
    with pytest.raises(ValueError):
        parse("s_clause 1\n"+p.source)


def test_proposal():
    src = f"""{load(1)}
v_add_f32 v7, v8, v9
{load(2)}
s_waitcnt vmcnt(1)
{load(3)}
v_add_f32 v0, v8, v9
{load(4)}
"""
    p = parse(src)
    graph = dependencies(p)
    allowed = set(range(7))
    rows = list(permutations(p, graph, allowed, path(7)))
    assert rows == [("burst_global_R", [0, 2, 1, 3, 4, 5, 6])]
    certify(p, graph, rows[0][1], {}, allowed, scopes=[list(range(7))])
    assert not list(permutations(p, graph, allowed - {1}, path(7)))
    assert not list(permutations(p, graph, allowed, path(2)+[dict(positions=[2, 3, 4, 5, 6])]))


def test_scalar_status():
    p = parse("s_min_u32 s2, s3, 256\ns_cselect_b32 s5, s6, s7")
    assert "scc" in p.code[0].writes
    assert any(e.kind == "RAW" and e.reason == "scc" for e in dependencies(p)["edges"])


def test_wait_controls():
    from asm_opt.bursts import stronger_waits
    p = parse("s_waitcnt vmcnt(5) lgkmcnt(0)\ns_waitcnt vmcnt(0)\ns_waitcnt vmcnt(9)")
    a, b = stronger_waits(p, path(2))
    assert a[2]["stronger_waits"] == {"0": "s_waitcnt vmcnt(2) lgkmcnt(0)"}
    assert b[2]["stronger_waits"] == {"0": "s_waitcnt vmcnt(0) lgkmcnt(0)"}


def test_branch_relocation():
    from asm_opt.bursts import check_hints, expanded_order
    def row(i, op, enc, pos):
        return dict(id=i, asm=op, encoding=enc, pc=pos*4)
    clauses = [dict(start=0, count=2)]
    assert expanded_order([0,1,2],clauses) == [-1,0,1,2]
    original = dict(metadata="x", pcs=[row(0,"load","1",0),row(1,"load","2",1),
                                       row(2,"s_branch 65533","BFA0FFFD",2)])
    new = dict(metadata="x", pcs=[row(-1,"s_clause 1","3",0),row(0,"load","1",1),
                                  row(1,"load","2",2),row(2,"s_branch 65532","BFA0FFFC",3)])
    check_hints(original,new,clauses)
    new["pcs"][-1]["encoding"] = "BFA0FFFD"
    with pytest.raises(ValueError):
        check_hints(original,new,clauses)
