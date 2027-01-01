from asm_opt.core import Group
from asm_opt.group.schedule import repeated_orders, schedules


def test_repeated_regions_use_local_names_and_edges():
    windows, groups = [], {}
    for i in range(4):
        a, b = f"x{i}", f"y{i}"
        ids = [10 * i, 10 * i + 1]
        groups[a], groups[b] = Group(a, (ids[0],)), Group(b, (ids[1],))
        edges = [(a, b)] if i == 3 else []
        bounds = dict(span=1, earliest=0, latest=10, ready_after=2, deadline=10)
        costs = {a: bounds, b: bounds}
        windows.append(dict(nodes={a: 42, b: 9}, edges=edges, ids=ids, windows=costs,
                            **schedules([a, b], edges, costs)))

    rows = repeated_orders(windows, groups)
    assert [[a["order"] for a in row["actions"]] for row in rows] == [
        [[1, 0], [11, 10], [21, 20]], [[1, 0], [21, 20]], [[11, 10]]
    ]
    assert len(repeated_orders(windows[:1], groups)) == 1


def test_priority_depends_on_pending_work_not_operation_identity():
    names = ["one", "two", "three"]
    groups = {name: Group(name, (i,)) for i, name in enumerate(names)}
    for asynchronous in names[1:]:
        costs = {name: dict(span=1, earliest=0, latest=20, ready_after=8 if name == asynchronous else 1,
                            deadline=20) for name in names}
        window = dict(nodes=dict(zip(names, range(3))), edges=[], ids=[0, 1, 2],
                      windows=costs, **schedules(names, [], costs))
        rows = repeated_orders([window], groups)
        assert len(rows) == 5
        assert rows[0]["choices"][0][1][0] == asynchronous
