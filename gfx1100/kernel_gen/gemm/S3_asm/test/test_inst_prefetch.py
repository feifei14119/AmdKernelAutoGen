"""Static and linked-code checks. No GPU or previous delivery required."""

import pytest

from S3_asm.inst_prefetch import OP, apply, source_distance, verify_image
from asm_opt.depctr import MODE2, protect
from asm_opt.frontend import parse


ENTRY = f"""    {MODE2}
    s_endpgm
.Lend:
.section .rodata,"a",@progbits
"""


def test_default_and_rejections():
    assert apply(ENTRY, None) == ENTRY
    assert source_distance(ENTRY) is None
    for invalid in (0, -1, 4, True, 2.0, "3"):
        with pytest.raises(ValueError, match="invalid instruction prefetch"):
            apply(ENTRY, invalid)
    with pytest.raises(ValueError):
        apply(apply(ENTRY, 3), 3)
    with pytest.raises(ValueError):
        apply(ENTRY.replace(MODE2, "s_nop 0"), 2)
    for bad in (f"{OP} 0", f"{OP} 1", f"{MODE2}\n{OP} 1\n{OP} 1"):
        with pytest.raises(ValueError):
            source_distance(bad)


@pytest.mark.parametrize("distance", (1, 2, 3))
def test_mode2_flat_and_guard(distance):
    source = protect(apply(ENTRY, distance))
    p = parse(source)
    flat = p.render(list(range(len(p.code))), flat=True)
    assert source_distance(source) == source_distance(flat) == distance
    assert p.code[0].text == MODE2 and p.code[1].fixed
    assert p.code[1].text == f"{OP} {distance}"
    assert p.code[-1].op == "s_endpgm"
    image = (bytes.fromhex(f"1a0880b9 02000000 0{distance}0084bf 0000b0bf")
             + bytes.fromhex("00009fbf") * 92)
    verify_image(image, distance)
    for bad in (image[:-4], image[:-128], image[:-4] + bytes(4), image[4:]):
        with pytest.raises(ValueError):
            verify_image(bad, distance)
    with pytest.raises(ValueError):
        verify_image(image, 1 + distance % 3)


def test_product_linked_and_timed(tmp_path):
    from S3_asm.bench import prepare_code_object
    from S3_asm.lower import emit
    from S3_asm.product import admit
    from S3_asm.test.test_products import baseline
    from asm_opt.harness import ROCM, build
    from asm_opt_plugin.measure_core import build as timed_build

    if not (ROCM / "llvm/bin/clang").is_file():
        pytest.skip("ROCm LLVM required for gfx1100 CO tests")
    b = baseline("AB")
    b.pipe["inst_prefetch_distance"] = 3
    name = b.cand["kernel_symbol"]
    p, flat = emit(admit(b), tmp_path)
    assert source_distance(p.source) == source_distance(flat.source) == 3
    for suffix in (".s", ".flat.s"):
        source = tmp_path / (name + suffix)
        build_dir = tmp_path / ("build" + suffix)
        co = prepare_code_object(name, source, None, build_dir)
        external = prepare_code_object(name, None, co["code_object"], build_dir)
        assert co["code_object_sha256"] == external["code_object_sha256"]

    info = build(tmp_path / "audit", flat.source, name, list(range(len(flat.code))))
    assert info["pcs"][1]["encoding"] == "BF840003"
    assert info["pcs"][-1]["asm"] == "s_endpgm"
    timed = timed_build(tmp_path, flat.source, "timed", 576, 768, name)
    lo, hi = timed["same_core_bytes"]
    assert 0 < lo < hi
    for suffix in (".text", ".clock.text"):
        verify_image((tmp_path / ("timed" + suffix)).read_bytes(), 3)
