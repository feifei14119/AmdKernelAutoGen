"""Baseline calibration and hardware-independent traffic helpers."""
from math import ceil, gcd

from algorithm_input import gemm

# Base parameters for hardware snapshot collection.
PROFILE = {
    "card": "Radeon RX 7900 XTX / Navi31 / gfx1100",
    "wgp": 48,
    "simds_per_wgp": 4,
    "wgps_per_sa": 4,
    "wave": 32,
    "waves_per_simd": 16,
    "gl0_per_cu": 32768,
    "gl1_per_sa": 262144,
    "gl2_chip": 6291456,
    "line_bytes": 128,
    "lds_per_wgp": 131072,
    "lds_per_block": 65536,
    "lds_banks": 32,
    "bank_bytes": 4,
    "lds_granule": 1024,
    "vgpr_per_simd": 1536,
    "vgpr_granule_wave32": 24,
    "vgpr_limit": 256,
    "normal_sgpr_per_wave": 106,
    "dram_read_GBs": 901.87,
    "dram_write_GBs": 867.81,
    "gl2_read_GBs": 2608.14,
    "lds_read_GBs": 17489.66,
    "clock_MHz": 2482,
    "gl2_write_GBs": 1804.46,
    "mall_bytes": 100663296,
    "mall_read_GBs": 2669.38,
    "mall_write_GBs": 1441.33,
    "scalar_read_GBs": 626.36,
    "mem_clock_MHz": 1249,
    "bus_bits": 384,
    "wmma_issue_cycles": 32,
    "dispatch_us": 4.49,
    "chase_cycles": {
        "GL0": 100.25,
        "GL1": 154.47,
        "GL2": 265.03,
        "MALL": 450.72,
        "DRAM": 721.09,
        "LDS": 43.719
    },
    "compute_Tops": {
        "fp16": 145.1339,
        "bf16": 149.569,
        "int8": 149.7746,
        "fp32": 32.7895
    },
    "sources": {
        "topology": "KFD gfx_target_version=110000 properties + hw_prob/hierarchy; hw_prob/{gl0,gl1,gl2} capacity probes",
        "registers": "doc/RDNA3 ISA §3.3.1–2; GFX11 Shader Programming Guide §3.3.2.1 (Navi31)",
        "instructions": "doc/RDNA3 ISA §7.9, table 33 and wave32 fragment mapping",
        "compute": "hw_prob/compute/bench.hip, RESULT measured: wmma_f16/bf16/i8 and fp32_fma",
        "bandwidth": "hw_prob/bandwidth/bench.hip: width=16, 4/64/256 MiB GL2/MALL/DRAM read and write; width=4 DRAM read",
        "lds": "hw_prob/lds/bench.hip: CAP, CONC, STRIDE, CHIP ds_read_b32",
        "latency": "hw_prob/{gl0,gl1,gl2,infinity} WS at 32,256,6144,98304,114688 KiB; lds LAT ds_read_b32",
        "peak": "KFD max_engine_clk_fcompute, mem_clk_max and bus width; GFX11 Shader Programming Guide §4.6.10",
        "calibration": "local RX 7900 XTX, ROCm 7.2; saved calibration, no probe runs required",
        "dispatch_us": "unit_test/gemm/hip/bench.cpp --dispatch-probe: empty module kernel, same 9 kernargs, 9 x 128 launches, hipEvent batch median"
    }
}


def panel_bytes(outer, inner, contiguous_inner, ld, elem, profile=PROFILE):
    """Approximate distinct cache-line bytes of a rectangular panel with an aligned base."""
    lines, run = (outer, inner) if contiguous_inner else (inner, outer)
    line = profile["line_bytes"]
    # Average offset over major strides and successive tile starts; exact for aligned rows.
    alignment = gcd(gcd(ld*elem, run*elem), line)
    per_run = max(line, run*elem + line-alignment)
    # Adjacent short runs can occupy the same line.
    return min(lines*per_run, ceil(((lines-1)*ld+run)*elem/line)*line + line-alignment)


def fit(capacity, footprint):
    return min(1., capacity/max(1, footprint))


def references(p, profile=PROFILE):
    simds = profile["wgp"] * profile["simds_per_wgp"]
    ops_cycle = (profile["wave"] * 4 if p.dtype == "fp32"
                 else 2 * 16**3 / profile["wmma_issue_cycles"])
    peak = simds * ops_cycle * profile["clock_MHz"] / 1e6
    bw = profile["mem_clock_MHz"] * 16 * profile["bus_bits"] / 8000
    payload = gemm.logical_bytes(p.m, p.n, p.k, p.dtype)
    return {"compute_Tops": peak, "dram_GBs": bw, "logical_bytes": payload,
            "useful_ops": gemm.useful_ops(p.m, p.n, p.k), "ridge_ops_per_byte": peak*1000/bw}
