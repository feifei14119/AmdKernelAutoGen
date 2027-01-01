import pytest
from .lineage_audit import compare


def test_links_on_identical_programs_only():
    root = dict(id="r", plain_sha256="root", source_sha256="asm")
    a = dict(id="a", parent="r", plain_sha256="first", origin="position")
    b = dict(id="b", parent="a", plain_sha256="second", origin="refine")
    old = root, {"a":a, "b":b}, [1,1]
    new = root, {"a":a, "b":dict(b, parent="projected")}, [1,1]
    result = compare(old, new)
    assert result["before"]["linked_depth"] == {1:1, 2:1}
    assert result["after"]["unresolved_ancestry"] == 1
    assert result["common_binary_transitions"] == result["only_before"] == 1
    with pytest.raises(ValueError):
        compare(old, (dict(root, source_sha256="different"), *new[1:]))
    with pytest.raises(ValueError):
        compare(old, (root, {"a":dict(a, parent="a")}, [1]))
