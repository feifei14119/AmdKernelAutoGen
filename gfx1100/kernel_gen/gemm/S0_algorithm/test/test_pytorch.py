from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from S0_algorithm.report.pytorch import mm, prepare, strides, verify


def test_padded_strides():
    assert strides(7, 3, 5, "crc", 9, 4, 8) == ((1, 9), (4, 1), (1, 8))
    assert strides(7, 3, 5, "rcr", 5, 5, 3) == ((5, 1), (1, 5), (3, 1))


@pytest.mark.parametrize("args", [
    (7, 3, 5, "rcr", 4, 5, 3),
    (7, 3, 5, "rcr", 5, 4, 3),
    (7, 3, 5, "rcr", 5, 5, 2),
    (7, 3, 5, "rcc", 5, 5, 3),
    (7, 3, 5, "bad", 7, 5, 7),
    (0, 3, 5, "rcr", 5, 5, 3),
])
def test_invalid_layout(args):
    with pytest.raises(ValueError):
        strides(*args)


def test_padded_mm_and_corruption():
    torch = pytest.importorskip("torch")
    a, b, c = prepare(7, 3, 5, "crc", "fp32", 9, 4, 8, device="cpu")
    assert (a.stride(), b.stride(), c.stride()) == ((1, 9), (4, 1), (1, 8))
    assert mm(a, b, c) is c
    verify(a, b, c)
    c[1, 2] += 1
    with pytest.raises(AssertionError):
        verify(a, b, c)
    with pytest.raises(ValueError):
        mm(a.half(), b.half(), c.half())
    assert c.dtype == torch.float32
