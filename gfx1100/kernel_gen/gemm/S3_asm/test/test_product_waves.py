"""Product lowering and guarded LDS publication across independent TG widths."""

import pytest

from S3_asm.lower import emit
from S3_asm.product import Product, admit, render
from S3_asm.test.test_products import baseline
from asm_opt.core import read
from asm_opt_plugin.mapping import mapping_for
from gemm_types import Problem


@pytest.mark.parametrize("waves", range(1, 17))
def test_product_wave32_widths(waves, tmp_path):
    # One side is shared by all waves. For non-divisors of the shared
    # panel's pack count, the final copy must guard exactly its active waves.
    side, grid = ("A", (1, waves)) if waves % 2 else ("B", (waves, 1))
    problem = Problem(6 * 32 * grid[0], 8 * 32 * grid[1], 1280, "fp16", "rcr", (0, 0, 0))
    b = admit(baseline(side, grid, (2, 2), problem))
    r = Product(b)
    assert r.waves == waves and r.threads == waves * 32
    hip = render(b, "hip")
    assert f"#define WaveM {grid[0]}\n#define WaveN {grid[1]}\n" in hip
    assert "#define WaveCnt (WaveM * WaveN)" in hip
    assert "constexpr unsigned kThreads = 32 * WaveCnt;" in hip
    _, flat = emit(b, tmp_path)
    assert f".reqd_workgroup_size: [{r.threads}, 1, 1]" in flat.source
    doc = read(tmp_path / "gemm_test.semantic.json")
    assert doc["attributes"]["waves"] == waves
    assert all(path["waves"] == waves for path in doc["loops"])
    assert mapping_for(flat, b, doc).check(list(range(len(flat.code))))
    remainder = (r.rows[side] * r.chunks) % r.threads
    masks = [x.id for x in flat.code if x.text == "s_cselect_b32 exec_lo, -1, 0"]
    assert bool(masks) == bool(remainder)
    for pc in masks:
        assert flat.code[pc - 1].text == f"s_cmp_lt_u32 s3, {remainder}"
        active = (x for x in flat.code[pc + 1:] if x.op != "s_waitcnt_depctr")
        assert next(active).op in ("global_load_b128", "ds_store_b128")
        assert next(active).text == "s_mov_b32 exec_lo, -1"


def test_wave_and_input_abi_must_match_ir():
    b = baseline("A")
    b.pipe["waves_per_tg"] += 1
    with pytest.raises(ValueError, match="wave geometry"):
        Product(b)
    b.pipe["waves_per_tg"] -= 1
    b.pipe["pre_shuffle"] = "AB"
    for tag in ("", "_packB32", "_packAB16", "_packAB32_packA32"):
        b.cand["kernel_symbol"] = f"gemm{tag}_test"
        with pytest.raises(ValueError, match="input packing"):
            Product(b)
    b.cand["kernel_symbol"] = "gemm_packAB32_test"
    assert Product(b).pre_shuffle == "AB"
    del b.pipe["pre_shuffle"]
    with pytest.raises(ValueError, match="input packing"):
        Product(b)


@pytest.mark.parametrize("width", [1, 5, 16])
def test_product_diagnostics_use_all_wave_records(tmp_path, width):
    from unittest.mock import Mock

    from S3_asm.measure_products import Clock, collect
    from asm_opt.core import sha

    clock = Clock.__new__(Clock)
    clock.worker = Mock()
    clock.auto5 = True
    clock.settle = False
    clock.folder = tmp_path
    request = dict(
        id="test", kernel="gemm_test", k=320, m=384, n=1536,
        rotation={"copies": 4}, waves=width,
    )
    for ext, field in (("co", "plain_sha256"), ("clock.co", "clock_sha256")):
        path = tmp_path / ("test." + ext)
        path.write_text(ext)
        request[field] = sha(path)
    lines = [
        f"0,131,{rep},{tg},{wave},0,0,0,0,160,{3000 + wave}\n"
        for rep in range(2) for tg in range(48) for wave in range(width)
    ] + ["AUTO5 5100\n", "CLOCK 100000 128 2.1 0\n", "ENVELOPE_NS 3000 3000\n"]
    clock.worker.request.return_value = lines.copy()
    entry, maxima = collect(clock, request, 2, 131)
    assert maxima == [2999 + width] * 96
    assert entry["ticks"] == [160] * (96 * width)
    assert clock.worker.request.call_args.args[0].endswith(f" 0 320 {width} 0")
    lines[0], lines[1] = lines[1], lines[0]
    clock.worker.request.return_value = lines
    with pytest.raises(ValueError, match="wave record order"):
        collect(clock, request, 2, 131)
    clock.worker.request.return_value = ["OVERSIZED 600000\n"]
    invalid, maxima = collect(clock, request, 2, 131)
    assert invalid["invalid"] == "600000" and not maxima
