"""Calibration contract shared by the profile audit and the Design preflight."""

from dataclasses import dataclass

from gemm_types import OP
from hardware import LDS_FIELDS, MATH_OPS, PROFILE, TRACE_DS, TRACE_WAVES


@dataclass(frozen=True)
class Requirement:
    field: str
    operation: str
    probe: str
    unit: str
    conditions: tuple = ()

    @property
    def id(self):
        return self.field + "".join(f"/{k}={v}" for k, v in self.conditions)


def need(field, operation, probe, unit, **conditions):
    return Requirement(field, operation, probe, unit, tuple(sorted(conditions.items())))


def base(field):
    root, _, key = field.partition(".")
    if root.endswith("_GBs"):
        probe = "gl1" if root == "gl1_read_GBs" else "lds" if root.startswith("lds_") else "bandwidth"
        cond = {}
        if probe == "bandwidth":
            size = {"gl2": 4, "mall": 64, "dram": 256, "scalar": 256}[root.split("_")[0]]
            cond = dict(
                working_set_MiB=size,
                width_B=4 if root == "scalar_read_GBs" else 16,
                engine="kernel",
                threads=256,
                align_B=0,
            )
        elif probe == "gl1":
            cond = dict(working_set_KiB=128, width_B=16)
        return need(field, "global_store" if "write" in field else "global_load", probe, "GB/s", **cond)
    if root == "chase_cycles":
        return need(
            field,
            "memory_latency",
            {"MALL": "infinity", "DRAM": "infinity"}.get(key, key.lower()),
            "GFX cycles",
            cache=key,
        )
    if root in LDS_FIELDS:
        return need(field, "residency", "lds_residency", "B")
    if root.startswith("lds_") or root == "bank_bytes":
        return need(field, "lds_allocation", "lds", "banks" if root == "lds_banks" else "B")
    if root.endswith("_MHz"):
        return need(field, "clock", "freq", "MHz")
    if root == "dispatch_us":
        return need(field, "launch", "dispatch", "µs")
    if root == "wmma_issue_cycles":
        return need(field, "peak_reference", "compute", "GFX cycles")
    if root == "compute_Tops":
        return need(field, "historical_reference", "compute", "TOPS", dtype=key)
    unit = {
        "line_bytes": "B",
        "bus_bits": "bits",
        "wave": "lanes",
        "card": "name",
        "vgpr_per_simd": "VGPR",
        "vgpr_limit": "VGPR",
        "vgpr_granule_wave32": "VGPR",
    }.get(root, "count")
    for cache, probe in (("gl0", "gl0"), ("gl1", "gl1"), ("gl2", "gl2"), ("mall", "infinity")):
        if root.startswith(cache):
            return need(field, "cache_capacity", probe, "B")
    return need(field, "geometry", "hierarchy", unit)


COMMON = (
    "card",
    "wave",
    "wgp",
    "simds_per_wgp",
    "wgps_per_sa",
    "waves_per_simd",
    "vgpr_per_simd",
    "vgpr_granule_wave32",
    "vgpr_limit",
    "clock_MHz",
    "mem_clock_MHz",
    "bus_bits",
    "line_bytes",
    "gl0_per_cu",
    "gl1_per_sa",
    "gl2_chip",
    "gl1_read_GBs",
    "gl2_read_GBs",
    "dram_write_GBs",
    "dispatch_us",
)
LDS = LDS_FIELDS


def math(isa, waves=None):
    yield need("acc_reuse_cycles." + isa, "accumulator", "compute", "GFX cycles", isa=isa)
    if waves is None:
        yield need("math_wave_cycles." + isa, "compute", "compute", "GFX cycles/instruction", isa=isa)
    else:
        yield need(
            f"wmma_tg_cycles.{waves}.{isa}",
            "compute",
            "issue_trace",
            "GFX cycles/instruction",
            isa=isa,
            waves_per_tg=waves,
        )


def barrier(waves):
    return need(f"barrier_cycles.{waves}", "barrier", "lds", "GFX cycles", waves_per_tg=waves)


def ds(op, width, waves=None):
    cond = dict(width_B=width, direction=op)
    key = op + str(width)
    yield need("lds_completion_cycles." + key, "ds_" + op, "lds", "GFX cycles", **cond)
    yield need(
        "lds_read_GBs" if key == "read4" else "lds_stream_GBs." + key, "ds_" + op, "lds", "GB/s", **cond
    )
    if waves:
        path = "instructions" if waves == 4 else "other_waves." + str(waves)
        yield need(
            f"lds_issue.{path}.{key}.period",
            "ds_" + op,
            "issue_trace",
            "GFX cycles/instruction",
            waves_per_tg=waves,
            **cond,
        )


def requirements(dtype, waves, staged, layout, widths, caches):
    yield from map(base, COMMON)
    isa = OP[dtype].split()[0]
    if dtype != "fp32":
        yield base("wmma_issue_cycles")
    yield from math(isa, None if dtype == "fp32" else waves)
    for cache in caches:
        yield base("chase_cycles." + cache.upper())
    if set(caches) - {"gl2"}:
        if "dram" in caches:
            yield base("mall_bytes")
        yield base("mall_read_GBs")
    if "dram" in caches:
        for width in sorted(set(widths)):
            field = "dram_read_GBs" if width == 16 else "scalar_read_GBs"
            cond = dict(base(field).conditions)
            cond["width_B"] = width
            yield need(field, "global_load", "bandwidth", "GB/s", **cond)
    if staged:
        yield from map(base, LDS)
        if waves > 1:
            yield barrier(waves)
        yield from ds("read", 16 if layout == "xor16" and dtype != "fp32" else 4, waves)
        yield from ds("write", 16 if layout == "xor16" else 4, waves)


def full_contract():
    for field, value in PROFILE.items():
        if field == "sources" or field == "lds_read_GBs":
            continue
        if isinstance(value, dict):
            yield from (base(field + "." + k) for k in value)
        else:
            yield base(field)
    yield base("gl1_read_GBs")
    for isa in sorted(MATH_OPS):
        yield from math(isa)
    for waves in range(1, 33):
        yield barrier(waves)
    for op in ("read", "write"):
        for width in (4, 16):
            yield from ds(op, width)
    for op in ("read", "write"):
        for width in (8, 12):
            yield need(
                f"lds_completion_cycles.{op}{width}",
                "ds_" + op,
                "issue_trace",
                "GFX cycles",
                direction=op,
                width_B=width,
                waves_per_tg=1,
            )
    for waves in sorted(TRACE_WAVES):
        for isa in sorted(MATH_OPS - {"v_fma_f32"}):
            yield need(
                f"wmma_tg_cycles.{waves}.{isa}",
                "compute",
                "issue_trace",
                "GFX cycles/instruction",
                isa=isa,
                waves_per_tg=waves,
            )
        for key in sorted(TRACE_DS):
            path = "instructions" if waves == 4 else "other_waves." + str(waves)
            direction = "read" if key.startswith("read") else "write"
            yield need(
                f"lds_issue.{path}.{key}.period",
                "ds_service",
                "issue_trace",
                "GFX cycles/instruction",
                direction=direction,
                width_B=int(key.removeprefix(direction)),
                waves_per_tg=waves,
            )
