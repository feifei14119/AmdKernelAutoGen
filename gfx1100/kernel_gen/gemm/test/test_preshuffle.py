"""Check packed panel permutation without using either GPU backend."""
from pathlib import Path
import subprocess


def test_input_packing(tmp_path):
    src = tmp_path / "pack.cpp"
    src.write_text(r"""
#include "common/preshuffle.inc"
#include <cassert>
int main() {
    for (unsigned tile : {16, 32, 48, 64}) {
        const unsigned rows = 37, k = 3 * tile, ld = k + 8;
        std::vector<unsigned short> raw(rows * ld);
        for (unsigned i=0; i<raw.size(); ++i) raw[i] = i;
        for (std::string sides : {"A","B","AB"}) {
            InputPacking p("test_pack"+sides+std::to_string(tile)+"_case");
            assert(p.a == (sides=="B" ? 0 : tile));
            assert(p.b == (sides=="A" ? 0 : tile));
            auto data = packPanels(raw,rows,k,ld,tile);
            for (unsigned i=0; i<rows*k; ++i) {
                auto row = i / tile % rows;
                auto col = i / (rows*tile) * tile + i % tile;
                assert(data.at(i) == row * ld + col);
            }
        }
    }
    assert(!InputPacking("ordinary").a && !InputPacking("ordinary").b);
    for (auto tag : {"_pack_", "_packBA16_", "_packA17_", "_packAB0_", "_packB16_packA16_"}) {
        try { InputPacking bad(tag); return 1; } catch (const std::invalid_argument&) {}
    }
}
""")
    exe = tmp_path / "test"
    subprocess.run(["c++", "-std=c++17", "-I", str(Path(__file__).resolve().parents[1]),
                    str(src), "-o", str(exe)], check=True)
    subprocess.run([exe], check=True)


def test_backend_pitches():
    from S3_asm.product import render
    from S3_asm.test.test_products import baseline
    for route in ("", "A", "B", "AB"):
        for packed in ("A", "B", "AB"):
            b = baseline(route)
            b.pipe["pre_shuffle"] = packed
            b.cand["kernel_symbol"] += f"_pack{packed}32_test"
            hip = render(b, "hip")
            asm = render(b, "s")
            assert ".set TILE_K, 32" in asm
            for side, extent in (("A", "M"), ("B", "N")):
                reg = f"s[s_{extent.lower()}]"
                pitch = f"s[s_ld{side.lower()}]"
                active = side in packed
                assert (f"physical_k(t) * {extent} +" in hip) == active
                assert (f"s_mul_i32 {reg}, {reg}, 64" in asm) == active
                assert (f"s_mov_b32 {pitch}, TILE_K" in asm) == active
                assert (f"s_mul_i32 s[s_byte_k], s[s_byte_k], {reg}" in asm) == active
