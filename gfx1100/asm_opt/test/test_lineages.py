"""Producer names cannot buy access to the measurement lane."""

from asm_opt.micro.lineages import joint_priority, interleave, rotate, parent_streams


def test_rank_is_independent_of_tag_and_mechanism():
    def rank(family, mechanism, cost):
        row = dict(family=family, parent="x", action=dict(mechanism=mechanism), prediction=cost)
        return joint_priority(row, [], "rename_", "baseline")
    assert rank("rename_repeat_a", "cyclic_split", 11) == rank("rename_z", "plain", 11)
    assert rank("rename_repeat_a", "cyclic_split", 11) > rank("rename_z", "plain", 9)


def test_lanes_are_lazy_under_rotation_and_rejections():
    def infinite():
        while True:
            yield 0
    assert next(interleave(rotate([infinite(), [], [42]], 1))) == 42

    def edits(order, operation):
        if operation == "reject":
            raise ValueError("requires proof")
        yield operation
        yield operation

    rejected = []
    sources = [([i], name, i) for i, name in enumerate(("a", "reject", "b"))]
    assert [x[2] for x in parent_streams(edits, sources, rejected)] == [0, 2, 0, 2]
    assert rejected == ["requires proof"]
