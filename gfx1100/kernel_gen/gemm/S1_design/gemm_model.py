"""Estimate GEMM throughput from resource-checked IR, independent of the schedule builder."""

from gemm_costs import references
from gemm_types import BYTES, Problem


def evaluate_pipeline(ir, profile):
    spec = ir["problem"]
    p = Problem(*(spec[k] for k in ("m", "n", "k", "dtype", "layout")), tuple(spec["padding"]))
    model = {}
    from scheduler.model import BASIS, analyze

    model["coreloop"] = analyze(ir, p, profile, model)
    allocation = ir["resources"]
    widths = ir["vgpr_thread_groups"][0]["vgpr_per_slot"]
    bk = ir["block_mnk"][2]
    for field in ("vgpr_est", "vgpr_rounded", "lds_bytes", "lds_allocated_B", "resident_blocks_per_wgp_est"):
        model[field] = allocation[field]
    model.update(
        resources=allocation,
        copy_slots=ir["copy_slots"],
        operand_vgpr_sets=ir["fragment_sets"],
        block_mnk=ir["block_mnk"],
        wave_mn=ir["wave_mn"],
        grid_mn=ir["grid_mn"],
        grid=ir["grid"],
        waves=ir["waves_per_tg"],
        threads=ir["waves_per_tg"] * profile["wave"],
        instruction=ir["instruction"],
        outputs_per_lane=widths["V_D"],
        lds_buffers=ir["lds_slots"],
        lds_bank_degree=ir["lds_bank_degree"],
        lds_layout=ir["lds_layout"],
        stage_bytes=allocation["lds_bytes"] // max(1, ir["lds_slots"]),
        prefetch_vgpr=ir["copy_slots"] * (widths.get("Vcopy_A", 0) + widths.get("Vcopy_B", 0)),
        global_load_bytes_per_lane=model["coreloop"]["ir_work"]["load_widths"],
        coreloop_k=bk * ir["tiles_per_round"],
        access_version=1,
    )
    if "rings" in ir:
        # A logical TileK has one panel per staged side. Physical allocations
        # repeat each panel independently, not the whole logical TileK.
        strides = {
            x: rows * (bk + ir["lds_pad"]) * BYTES[p.dtype]
            for x, rows in zip("AB", ir["block_mnk"])
            if x in ir["rings"]
        }
        copy_vgpr = {x: widths["Vcopy_" + x] * r["copy"] for x, r in ir["rings"].items()}
        model.update(
            lds_stride_B=strides,
            stage_bytes=sum(strides.values()),
            copy_vgpr_by_side=copy_vgpr,
            prefetch_vgpr=sum(copy_vgpr.values()),
        )
    launch = model["launch"]
    refs = references(p, profile)
    model.update(
        model_us=launch["model_us"],
        device_us=launch["device_us"],
        model_Tops=launch["rate_Tops"],
        model_compute_pct=100 * launch["rate_Tops"] / refs["compute_Tops"],
        effective_GBs=refs["logical_bytes"] / launch["model_us"] / 1000,
        timing_basis=BASIS,
    )
    model["bottleneck"] = (
        "发射时间下限" if launch["device_us"] < profile["dispatch_us"] else model["coreloop"]["bottleneck"]
    )
    model["model_effective_bw_pct"] = 100 * model["effective_GBs"] / refs["dram_GBs"]
    model["full_tiles"] = all(x % y == 0 for x, y in zip((p.m, p.n, p.k), ir["block_mnk"]))
    return model
