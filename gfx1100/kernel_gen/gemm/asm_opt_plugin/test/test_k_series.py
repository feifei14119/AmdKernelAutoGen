import pytest

from asm_opt_plugin.baseline import RegressionCases


@pytest.mark.parametrize("period,expected", [
    (3, [2, 20, 38, 56]),
    (18, [2, 20, 38, 56]),
    (19, [20, 39, 58, 77]),
    (30, [20, 50, 80, 110]),
])
def test_series_preserves_native_exit(period, expected):
    cases = RegressionCases()
    cases.cand = {"problem": {"m": 64, "n": 32}}
    cases.pipe = {"tiles": 20}
    cases.bk = 16
    cases.case = lambda m, n, k: k
    assert cases.slopes(period) == [x * cases.bk for x in expected]


@pytest.mark.parametrize("alignment,expected", [(1, 7), (2, 8), (4, 8)])
def test_regression_preserves_nonzero_aligned_padding(alignment, expected):
    cases = RegressionCases()
    cases.cand = dict(problem=dict(dtype="fp16", layout="rcr"), model=dict(threads=64, lds_bytes=0),
                      launch_contract=dict(tile=[64, 32, 16], ld_multiple=[8, 8, alignment],
                                           shape="full_tiles"))
    cases.pipe = {"block_mnk": [64, 32, 16]}
    cases.bk = 16
    rows = cases.regression(3)[1:]
    assert [r["padding"][2] for r in rows] == [expected, 0, expected, 0, expected]
    assert all(r["ld"][2] % alignment == 0 for r in rows)
