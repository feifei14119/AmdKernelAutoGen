import pytest
from gpu_sim.fast import Op
from gpu_sim.fast.bounds import path_evidence


def test_only_complete_timed_laps_are_mandatory():
    op = Op((), (), 0, 100, 900, 1, -1, (), 0, 0, 0)
    paths = [([0, 1, 2], {0: op, 1: op, 2: op}, 2)]
    order = [0, 1, 2]
    assert path_evidence(paths, order, 10)["issue_floor"] == 0
    result = path_evidence(paths, order, 10, 9)
    assert result["issue_floor"] == 11
    assert result["model_floor"] == 1500
    paths.append(([0], {0: op}, 3))
    assert path_evidence(paths, order, 10, 9)["issue_floor"] == 2
    assert path_evidence(paths, order, 2, 2)["issue_floor"] == 0
    with pytest.raises(ValueError):
        path_evidence(paths, order, 2, 3)
