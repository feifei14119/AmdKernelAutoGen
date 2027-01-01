import pytest
from asm_opt.quality import quality, expected, baseline


def test_exact_ties():
    assert expected([1, 2, 3], 2) == pytest.approx(4 / 3)
    q = quality([100, 110, 120], [1, 1, 2])
    assert q["top"]["1"]["random_tie"] == pytest.approx(0.05)
    assert q["top"]["1"]["hit2_probability"] == 0.5
    assert q["top"]["3"]["random_pool"] == 0
    assert quality([120, 100, 110], [1, 2, 2], (2,))["top"]["2"]["random_tie"] == pytest.approx(
        0.05
    )
    assert baseline()["all_tied"] == 10
