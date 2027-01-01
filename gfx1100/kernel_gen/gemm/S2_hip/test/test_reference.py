"""Readability and schedule contracts for every HIP reference generator."""

import re

import pytest

from S3_asm.generate import FAMILIES, StaticInput, render
from S3_asm.test.test_fragment import inputs
from S3_asm.test.test_products import baseline


def check_entry(source, name):
    assert "#define WaveCnt (WaveM * WaveN)" in source
    assert "constexpr unsigned kThreads = 32 * WaveCnt;" in source
    helpers, kernel = source.split(f'void {name}(')
    assert "__device__ __forceinline__ void coreloop(" in helpers
    assert "__device__ __forceinline__ void write_back(" in helpers
    assert "state.coreloop(" in kernel and "state.write_back(C, ldc);" in kernel
    assert "__builtin_amdgcn_wmma_" not in kernel
    assert "[&]" not in source
    assert "addr_global_c(C, row, col, ldc)" in helpers
    assert all(f"addr_global_{side}(" in helpers for side in "ab")
    assert "unsigned ldc) {" in kernel
    assert "gridDim.x != grid_m * grid_n" in kernel


@pytest.mark.parametrize("slots", FAMILIES)
def test_full_panel_entry(slots):
    bk, _, _, stagger = FAMILIES[slots]
    b = StaticInput(dict(kernel_symbol="test_gemm", symbol="test"),
                    dict(staged="AB", stagger=stagger), bk, slots)
    source = render(b, "hip")
    check_entry(source, "test_gemm")
    assert "state.prologue();" in source
    assert "Panel lds[BuffCnt]" in source


@pytest.mark.parametrize("route", ["", "A", "B"])
def test_fragment_entry(route):
    b = inputs([2, 2], [2, 2, 2], route) if route else inputs([1, 3], [2, 4])
    source = render(b, "hip")
    check_entry(source, b.cand["kernel_symbol"])
    assert ("__shared__" in source) == bool(route)
    assert source.count("__builtin_amdgcn_wmma_") == (6 if route else 4)


@pytest.mark.parametrize("route", ["", "A", "B", "AB"])
def test_product_preserves_phase_order_and_storage(route):
    b = baseline(route)
    source = render(b, "hip")
    check_entry(source, b.cand["kernel_symbol"])
    assert ("__shared__" in source) == bool(route)
    for side in "AB":
        for access in ("load", "store"):
            assert (f"addr_lds_{side.lower()}_{access}(" in source) == (side in route)
    # Keep each scheduled barrier and each guarded future access in IR order.
    events = [step for phase in ("prologue", "coreloop") for step in b.pipe["phases"][phase]
              if step["op"] not in ("clear", "wait_vmem", "wait_lds")]
    assert re.findall(r";  // (\w+)$", source, re.M) == [step["id"][0] for step in events]
    assert source.count("__syncthreads();") == sum(step["op"] == "barrier" for step in events)


@pytest.mark.parametrize("side,grid,repeats", [
    ("A", (1, 4), (4, 1)), ("B", (4, 1), (1, 4)), ("", (1, 1), (2, 2)),
])
def test_archived_independent_row_reference(side, grid, repeats):
    from hardware import PROFILE_PATH, load_profile
    from scheduler.search import pair_lds

    b = baseline(side, grid, repeats)
    if side:
        assert pair_lds(b.pipe, load_profile(PROFILE_PATH)) == side
    serial = render(b, "hip")
    b.cand["writeback_policy"] = "serial"
    assert render(b, "hip") == serial
    from S3_asm.legacy_writeback import expected_choices
    b.cand["epilogue_choices"] = expected_choices(b.pipe)
    b.cand["writeback_policy"] = "independent_rows"
    hip = render(b, "hip")
    check_entry(hip, b.cand["kernel_symbol"])
    assert hip.split("// ---- Epilogue")[0] == serial.split("// ---- Epilogue")[0]
    assert f"kFragmentGroup = {2 if side == 'A' else 1};" in hip
    assert ("(i ^ (wave_id & 1u))" in hip) == (side == "A")
    assert ("(j ^ (wave_id & 1u))" in hip) == (side == "B")


@pytest.mark.parametrize("route,grid,repeats,pair", [
    ("", (1, 1), (2, 2), None),
    ("A", (1, 4), (4, 1), "A"),
    ("B", (4, 1), (1, 4), "B"),
    ("AB", (2, 2), (2, 3), None),
])
@pytest.mark.parametrize("width", [4, 8, 16])
@pytest.mark.parametrize("layout", ["compact", "padded", "xor"])
@pytest.mark.parametrize("granularity", ["single", "stripe", "wave"])
def test_product_lds_gather(route, grid, repeats, pair, width, layout, granularity):
    from gemm_pipeline import analyze_resources, lds_writeback
    from gemm_types import Problem
    from hardware import PROFILE_PATH, load_profile
    from scheduler.search import pair_lds

    hw = load_profile(PROFILE_PATH)
    # Padded ldc aligns exactly to the selected pack, including odd ldc for b32.
    m, n = (2 * 16 * waves * count for waves, count in zip(grid, repeats))
    problem = Problem(m, n, 640, "fp16", "rcr", (0, 0, width // 4))
    b = baseline(route, grid, repeats, problem)
    if pair:
        assert pair_lds(b.pipe, hw) == pair
    scalar = render(b, "hip")
    before = b.cand["lds"]
    cells = repeats[0] * repeats[1]
    group = dict(single=1, stripe=cells - 1, wave=cells)[granularity]
    b.cand["writeback"] = b.pipe["writeback"] = lds_writeback(b.pipe, width, group, layout)
    b.pipe["launch_contract"]["ld_multiple"][2] = width // 4
    b.cand["lds"] = analyze_resources(b.pipe, hw)["lds_bytes"]
    source = render(b, "hip")
    check_entry(source, b.cand["kernel_symbol"])
    pitch = 80 if layout == "padded" else 64
    assert b.cand["lds"] == max(before, grid[0] * grid[1] * group * 16 * pitch)
    assert source.count("__shared__") == 1
    assert ("Half8 inputs[" in source) == bool(route)
    assert "float output[WaveCnt][kFragmentsPerPass][kWmmaM][kLdsRowC]" in source
    assert f"kLdsRowC = {pitch} / sizeof(float)" in source
    assert f"kFragmentsPerPass = {group};" in source
    assert source.count("&lds.output[wave_id][slot][row][col]") == 2
    assert source.count("= physical_c_column(row,") == 2
    assert ("col ^ ((row & 1u) * (kWmmaN / 2))" in source) == (layout == "xor")
    assert "ldc % kVectorC" in source and "alignof(OutputPack)" in source
    pack = "float" if width == 4 else f"float __attribute__((ext_vector_type({width // 4})))"
    assert f"using OutputPack = {pack};" in source
    assert f"sizeof(OutputPack) == {width}" in source
    assert "OutputPack values;" in source
    assert "aligned(dst, alignment)" in source
    assert "ldc % kVectorC" not in scalar

    def core(text):
        return text.split("void coreloop(")[1].split("// ---- Epilogue")[0]

    assert core(source) == core(scalar)
    write = source.split("void write_back(")[1].split("};")[0]
    assert ("(i ^ (wave_id & 1u))" in write) == (pair == "A")
    assert ("(j ^ (wave_id & 1u))" in write) == (pair == "B")
    first, publish, gather = write.split("__syncthreads();")
    assert "remaining < kFragmentsPerPass ? remaining : kFragmentsPerPass" in first
    assert "publish_c(slot, fragment / kRepeatN, fragment % kRepeatN)" in publish
    assert "store_c_vectors(C, ldc, slot, row, col)" in gather
    for step in (publish, gather):
        assert "slot < count" in step and "fragment = first + slot" in step


@pytest.mark.parametrize("width", [4, 8, 16])
def test_legacy_single_fragment_lds_replay(width):
    from gemm_pipeline import replay_writeback

    b = baseline("AB")
    b.cand["writeback"] = b.pipe["writeback"] = replay_writeback(b.pipe, {"width_B": width})
    b.pipe["launch_contract"]["ld_multiple"][2] = width // 4
    source = render(b, "hip")
    assert "float output[WaveCnt][kWmmaM][kWmmaN]" in source
    assert "kFragmentsPerPass" not in source and "publish_c(i, j);" in source


@pytest.mark.parametrize("capacity", [2, 4])
def test_store_ring_keeps_serial_hip_capacity(capacity):
    """Design may subdivide one physical HIP pass into smaller logical stripes."""
    from gemm_pipeline import analyze_resources, lds_writeback
    from hardware import PROFILE_PATH, load_profile
    from knowledge_review import prepare
    from scheduler.product_options import space

    b = baseline("", (1, 1), (3, 3))
    hw = load_profile(PROFILE_PATH)
    b.pipe["resources"] = analyze_resources(b.pipe, hw)
    options = space(b.pipe, hw, prepare()["controls"], None)
    route = next(row for row in options["outputs"] if row["fragments_per_pass"] == capacity
                 and row["layout"] == "compact" and row["width_B"] == 16)
    ring = next(p for p in route["store_pipelines"] if p["slots"] > 1)
    assert ring["slots"] * ring["batch"] == capacity
    wb = lds_writeback(b.pipe, route["width_B"], route["fragments_per_pass"], route["layout"])
    b.cand["writeback"] = b.pipe["writeback"] = wb
    b.pipe["launch_contract"]["ld_multiple"][2] = wb["width_B"] // 4
    b.cand["lds"] = analyze_resources(b.pipe, hw)["lds_bytes"]
    source = render(b, "hip")
    assert wb["tail_fragments"] and wb["passes"] < ring["stripes"]
    assert f"kFragmentsPerPass = {capacity};" in source
    assert f"sizeof(lds.output) == {wb['scratch_B']}" in source
    assert f"/ kFragmentsPerPass == {wb['passes']}" in source
    assert "first += kFragmentsPerPass" in source


@pytest.mark.parametrize("route", ["", "B"])
def test_transposed_n16_b128_reference(route):
    from S3_asm.test.test_wide_writeback import wide
    b = wide(route, (2, 2), (2, 2), group=2, n_permutation=16)
    source = render(b, "hip")
    check_entry(source, b.cand["kernel_symbol"])
    assert "((lane_row16 >> 1) + 8 * (lane_row16 & 1u))" in source
    assert re.search(r"_w32\(\s*fragB[^,]+, fragA", source)
    assert "[lane_row16][8 * lane_half + e]" in source
    assert "__builtin_assume_aligned(dest, 16)" in source


def test_n16_ring_entry_and_overlap():
    from S2_hip.reference import entry
    from S3_asm.test.test_wide_writeback import wide
    wb = wide("", (1, 1), (2, 2), 16, 2, "compact", 16, 2).pipe["writeback"]
    source = entry("ring_test", writeback=wb)
    assert 'extern "C" __global__ __launch_bounds__(kThreads)\nvoid ring_test(' in source
    body = source.split("void write_back(")[1].split('extern "C"')[0]
    assert body.count("__syncthreads()") == 1
    assert re.findall(r"(publish_c|reload_c|commit_c|__builtin_amdgcn_wave_barrier)\(", body) == [
        "publish_c", "__builtin_amdgcn_wave_barrier", "publish_c", "reload_c",
        "__builtin_amdgcn_wave_barrier", "publish_c", "reload_c", "commit_c",
        "__builtin_amdgcn_wave_barrier", "publish_c", "reload_c", "commit_c",
        "__builtin_amdgcn_wave_barrier", "reload_c", "commit_c",
        "__builtin_amdgcn_wave_barrier", "commit_c"]
