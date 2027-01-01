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
