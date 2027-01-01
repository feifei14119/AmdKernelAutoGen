"""Compare the indexed walk to a deliberately unsummarized graph oracle."""

from collections import namedtuple
from random import Random

from asm_opt.analysis import register_edges
from asm_opt.core import Edge

Op = namedtuple("Op", "id reads writes")


def oracle(code, succ):
    pred = [[] for _ in code]
    for i, targets in succ.items():
        for j in targets:
            pred[j].append(i)
    result = set()
    for target in code:
        for name in set(target.reads) | set(target.writes):
            stack = [(i, i >= target.id) for i in pred[target.id]]
            seen = set()
            while stack:
                i, loop = stack.pop()
                if (i, loop) in seen:
                    continue
                seen.add((i, loop))
                node = code[i]
                if name in node.reads and name in target.writes:
                    result.add(Edge(i, target.id, "WAR", name, int(loop)))
                if name in node.writes:
                    if name in target.reads:
                        result.add(Edge(i, target.id, "RAW", name, int(loop)))
                    if name in target.writes:
                        result.add(Edge(i, target.id, "WAW", name, int(loop)))
                else:
                    stack.extend((j, loop or j >= i) for j in pred[i])
    return result


def test_same_register_in_both_roles():
    code = [Op(0, ["x", "a"], ["x"]), Op(1, [], []), Op(2, ["x"], ["x"])]
    succ = {0: [1, 2], 1: [2], 2: [2, 0]}
    actual = set(register_edges(code, succ))
    assert actual == oracle(code, succ)
    for kind in ["RAW", "WAR", "WAW"]:
        assert Edge(0, 2, kind, "x", 0) in actual
        assert Edge(2, 2, kind, "x", 1) in actual
        assert Edge(2, 0, kind, "x", 1) in actual


def test_graphs_with_merges_nonlocal_edges_and_cycles():
    rng = Random(508)
    names = ["a", "b", "c", "d", "e", "f"]
    for i in range(150):
        size = rng.randrange(1, 48)
        code = [
            Op(
                j,
                rng.sample(names, rng.randrange(4)),
                rng.sample(names, rng.randrange(3)),
            )
            for j in range(size)
        ]
        succ = {}
        for j in range(size):
            out = {j + 1} if j + 1 < size and rng.random() < 0.9 else set()
            if rng.random() < 0.25:
                out.add(rng.randrange(size))
            succ[j] = sorted(out)
        assert set(register_edges(code, succ)) == oracle(code, succ)
