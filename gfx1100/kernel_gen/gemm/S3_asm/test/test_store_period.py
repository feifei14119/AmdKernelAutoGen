"""Check every active lane of the packed store, independent of the address rule."""

from types import SimpleNamespace

import pytest
from S3_asm.product import Product
from operand_profile import store_period
from gemm_memory import pack_row


@pytest.mark.parametrize("waves", [1, 2, 4, 6, 8, 12])
@pytest.mark.parametrize("chunks", [2, 4, 6, 8, 10, 12, 14, 16])
def test_periodic_pack_displacements(waves, chunks):
    threads = waves * 32
    period = store_period(chunks, threads)
    for rows in [16, 48, 80, 128, 240, 384]:
        r = SimpleNamespace(
            chunks=chunks,
            threads=threads,
            rows={"A": rows},
            layout={"store_period": period},
        )
        packs = (rows * chunks + threads - 1) // threads

        def index(pack, lane):
            row, k = divmod(pack * threads + lane, chunks)
            return k * rows + pack_row(row, k, rows, chunks)

        seen = set()
        for pack in range(packs):
            owner, shift = Product.store_address(r, "A", pack)
            seen.add(owner)
            assert 0 <= owner <= pack
            for lane in range(min(threads, rows * chunks - pack * threads)):
                assert index(owner, lane) + shift == index(pack, lane)
        assert len(seen) == min(packs, period)
        r.layout = None
        assert Product.store_address(r, "A", packs - 1) == (packs - 1, 0)
