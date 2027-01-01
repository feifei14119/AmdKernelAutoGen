"""Whole-row VMEM base translation on full panels."""

from types import SimpleNamespace

import pytest

from S3_asm.product import Product
from operand_profile import global_bases, global_period


@pytest.mark.parametrize("waves", [4, 8, 12])
@pytest.mark.parametrize("chunks", [2, 4, 6, 8, 10, 12, 16, 18])
@pytest.mark.parametrize("multiple", [1, 2])
def test_row_translation(waves, chunks, multiple):
    T = 32 * waves
    step = global_period(chunks, T)
    rows = step * T * 3 // chunks
    packs = rows * chunks // T
    r = SimpleNamespace(
        layout=dict(global_periods={"B": step * multiple}),
        threads=T,
        permute_copy=False,
        chunks=chunks,
        packs={"B": packs},
        rows={"B": rows},
    )
    assert global_bases(rows, chunks, T) == step
    assert global_bases(rows + 1, chunks, T) == packs + 1
    for i in range(packs):
        j, advance = Product.global_address(r, "B", i)
        assert j < step * multiple
        assert Product.global_address(r, "A", i) == (i, 0)
        for tid in range(T):
            row, col = divmod(i * T + tid, chunks)
            parent, k = divmod(j * T + tid, chunks)
            assert (row, col) == (parent + advance, k)
            # Include nonzero K, padded LD and carry in the low half.
            base = (1 << 32) - 16
            ld = 8 * (chunks * 3 + 1)
            ptr = base + chunks * 16 + advance * ld * 2
            assert (
                ptr + parent * ld * 2 + 16 * k
                == base + chunks * 16 + row * ld * 2 + 16 * col
            )
    r.layout["global_periods"]["B"] = 0
    with pytest.raises(ValueError):
        Product.global_address(r, "B", 1)


def test_global_copy_preserves_whole_n16_groups():
    # Each pack advances by eight complete rows. A can translate by one
    # pack, but globally permuted B must advance by two to preserve N16.
    periods = {"A": 1, "B": 1}
    r = SimpleNamespace(
        layout=dict(global_periods=periods),
        threads=128,
        chunks=16,
        packs={"A": 4, "B": 4},
        rows={"A": 32, "B": 32},
        permute_copy=True,
    )
    assert Product.global_address(r, "A", 1) == (0, 8)
    with pytest.raises(ValueError, match="N16 global translation splits"):
        Product.global_address(r, "B", 1)
    periods["B"] = 2
    assert Product.global_address(r, "B", 3) == (1, 16)
