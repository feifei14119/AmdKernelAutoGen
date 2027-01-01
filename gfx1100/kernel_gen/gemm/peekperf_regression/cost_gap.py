"""Decompose the adopted kernel's time without fitting Design to that kernel."""

from math import isclose

from asm_opt.core import require
from gemm_model import evaluate_pipeline
from gemm_pipeline import analyze_resources, lower_pipeline
from gemm_types import Problem, Tile
from scheduler.graph import Graph, Structure
from scheduler.verifier import verify


def decompose(model_us, final_us, per_tile_us, tiles, fit):
    fitted_fixed = fit["intercept"]
    slope = fit["slope_per_tile"]
    model_remainder = model_us - tiles * per_tile_us
    return dict(
        tiles=tiles,
        model_per_tile=per_tile_us,
        fitted_per_tile=slope,
        model_remainder=model_remainder,
        intercept=fitted_fixed,
        fixed_delta=fitted_fixed - model_remainder,
        steady_delta=tiles * (slope - per_tile_us),
        residual=final_us - (fitted_fixed + tiles * slope),
        total=final_us - model_us,
        max_fit_residual=max(map(abs, fit["residuals"])),
    )


def analyze(base, series, info):
    c = base.cand
    model = c["model"]
    hw = c["profile"]
    schedule = base.pipe["schedule"]
    config = Tile(**c["tile"])
    column = "candidate_us" if info["level"] in ("L2", "isa_opt") else "baseline_us"
    unit = model["coreloop"]["us"] / base.pipe["tiles_per_round"]
    gap = decompose(model["model_us"], info["final_us"], unit, base.pipe["tiles"], series[column])
    # Check each short/long K independently. The launch bound includes
    # startup, tail and dispatch, so a linear extrapolation is insufficient.
    points = []
    for row in series["rows"]:
        spec = row["problem"]
        p = Problem(*(spec[k] for k in ("m", "n", "k", "dtype", "layout")), tuple(spec["padding"]))
        graph = Graph(p, config, Structure(**schedule["structure"]))
        ir = lower_pipeline(p, config, config.vgpr_buffers, graph=graph, order=schedule["order"])
        analyze_resources(ir, hw)
        verify(ir)
        cost = evaluate_pipeline(ir, hw)
        if spec == c["problem"]:
            require(isclose(cost["model_us"], model["model_us"]), "native bound drift")
        points.append(
            dict(
                k=p.k,
                device_us=cost["device_us"],
                model_us=cost["model_us"],
                measured_us=row[column],
                below_device=row[column] < cost["device_us"],
                below_dispatch=row[column] < hw["dispatch_us"],
            )
        )
    require(any(x["k"] == c["problem"]["k"] for x in points), "missing native K")
    return dict(
        **gap,
        side=column,
        points=points,
        dispatch_us=hw["dispatch_us"],
        clock_mhz=hw["clock_MHz"],
        bottleneck=model["coreloop"]["bottleneck"],
    )
