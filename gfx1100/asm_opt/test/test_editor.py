from itertools import permutations
import pytest
from asm_opt.analysis import dependencies
from asm_opt.frontend import parse
from asm_opt.micro.domain import Domain
from asm_opt.micro.editor import ScheduleEditor, destinations


def fixture(groups=()):
    p = parse(
        "\n".join(
            [f"v_mov_b32 v{i}, v8" for i in range(4)]
            + ["s_mov_b32 s1, 5", "v_add_f32 v5, v1, v2"]
        )
    )
    return Domain(p, dependencies(p), range(6), [list(range(6))], groups)


def test_moves():
    e = ScheduleEditor(fixture())
    assert e.move_after("v_mov_b32#1", "#3") == (0, 2, 3, 1, 4, 5)
    assert e.fork().move_before(1, 0) == (1, 0, 2, 3, 4, 5)
    assert e.undo() == tuple(range(6))
    assert e.move_block([0, 1], 2) == (2, 3, 0, 1, 4, 5)
    e.undo()
    with pytest.raises(ValueError):
        e.apply(
            [
                dict(op="swap", source=4, target=0),
                dict(op="insert", source=2, position=5),
            ]
        )
    assert e.order == tuple(range(6))
    assert 5 not in e.legal_positions(1)
    assert e.swap(3, 4) == (0, 1, 2, 4, 3, 5)


def test_layouts():
    e = ScheduleEditor(fixture())
    a, b, c = list(
        e.propose_layouts([0, 1, 2], [{"0": [4, 3]}, {1: [5]}, {0: [3], 1: [3]}])
    )
    assert a["order"] == [0, 4, 3, 1, 2, 5] and "rejected" in b and "rejected" in c
    assert e.order == tuple(range(6))
    for invalid in [True, -1, "#-1", "bad#0"]:
        with pytest.raises(ValueError):
            e.insert(invalid, 2)

    def guard(o):
        if o[0] == 4:
            raise ValueError("client rule")

    e = ScheduleEditor(fixture(), check=guard)
    assert e.legal_positions(4) == [1, 2, 3, 4, 5]
    e.fork().insert(4, 1)
    assert e.validate.cache_info().hits


def test_discontinuous_positions_and_bruteforce():
    d = fixture([dict(id="bundle", instructions=[1, 2], ordering="atomic")])
    ids, _, v, _ = d.regions[0]
    assert ScheduleEditor(d).legal_positions(4) == [0, 1, 3, 4, 5]
    for seq in permutations(ids):
        if not d.accepts(seq):
            continue
        for i, js in destinations(ids, v, seq):
            exact = []
            for j in ids:
                trial = list(seq)
                trial.insert(j, trial.pop(trial.index(i)))
                if d.accepts(trial):
                    exact.append(j)
            assert js == exact


def test_frontier_replay_and_combinations():
    from asm_opt.micro.positions import proposals, nominate

    d = fixture()
    parent = dict(id="a", order=[0, 4, 2, 1, 3, 5])
    traces = []
    pool = []
    for name, seq, pid, action, entry in proposals(d, [parent], [], 19, 2000, traces):
        assert list(ScheduleEditor(d, parent["order"]).apply(action["edits"])) == seq
        pool.append(dict(action=action, id=len(pool), order=seq))
    assert len(traces[0]["positions"]) == 6
    for i in d.ids:
        for j in ScheduleEditor(d, parent["order"]).legal_positions(i):
            seq = parent["order"].copy()
            seq.insert(j, seq.pop(seq.index(i)))
            assert seq == parent["order"] or any(x["order"] == seq for x in pool)
    selected = nominate(pool, 8, [])
    assert (
        len(selected) == 8 and selected[0]["action"]["mechanism"] == "position_insert"
    )
    assert any(len(x["action"]["edits"]) > 1 for x in pool)


def test_gap_layout_and_single_edit_found_without_a_pattern():
    from asm_opt.micro.positions import proposals

    for a, b in [
        ("s_mov_b32 s{}, 5", "v_mov_b32 v{}, 7"),
        ("v_mov_b32 v{}, 7", "s_mov_b32 s{}, 5"),
    ]:
        p = parse("\n".join([fmt.format(i) for fmt in (a, b) for i in range(5)]))
        d = Domain(p, dependencies(p), range(10), [list(range(10))])
        orig = dict(id="x", order=d.ids)
        assert any(
            tag == "position_layout"
            for tag, *_ in proposals(d, [orig], [], 11, 200, [])
        )
        parent = dict(id="y", order=[0, 1, 5, 6, 2, 7, 3, 8, 9, 4])
        assert any(
            o == [0, 5, 1, 6, 2, 7, 3, 8, 9, 4]
            for _, o, *_ in proposals(d, [parent], [], 11, 500, [])
        )


def test_independent_nonmatrix_sources_and_optional_lanes():
    from asm_opt.micro.positions import proposals, nominate

    groups = dict(
        S=[f"s_mov_b32 s{i}, 9" for i in range(4, 9)],
        V=[f"v_add_f32 v{i}, v21, v22" for i in range(4, 9)],
        D=[f"ds_load_b32 v{i}, v0" for i in range(10, 15)],
        G=[f"global_load_b32 v{i}, v0, s[0:1]" for i in range(15, 20)],
    )
    for first, second in [
        ("S", "V"),
        ("V", "S"),
        ("D", "V"),
        ("G", "S"),
        ("V", "G"),
        ("S", "D"),
    ]:
        p = parse(
            "\n".join(
                groups[first] + groups[second] + ["s_waitcnt vmcnt(0) lgkmcnt(0)"]
            )
        )
        d = Domain(p, dependencies(p), range(10), [list(range(10))])
        parent = dict(id="branch", order=[0, 1, 5, 6, 2, 7, 3, 8, 9, 4, 10])
        target = ScheduleEditor(d, parent["order"]).move_after(5, 0)
        rows = list(proposals(d, [parent], [], 112, 1000, []))
        assert any(tuple(o) == target for _, o, *_ in rows)
    assert nominate([dict(action=dict(mechanism="position_unknown"))], 1, []) == []


def test_client_rejection():
    e = ScheduleEditor(fixture(), check=lambda order: order[0] == 0)
    with pytest.raises(ValueError, match="client check"):
        e.swap(0, 1)
    assert e.order == tuple(range(6))
