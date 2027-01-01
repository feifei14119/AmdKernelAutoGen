"""Evidence-gated sclk queries for gfx1100, 48 groups of 128 threads, wave32, 49152 B."""

import argparse
import json
from pathlib import Path

from . import execution
from . import resource_data as rd
from .clock_model import require
from .clock_probe import FIXTURE, SOURCE, sha


def load(name, digest):
    f = rd.ARCHIVE.with_name(name)
    require(sha(f) == digest, "calibration drift")
    return json.loads(f.read_text())


def estimate(*, grid, threads, wave_size, lds_bytes, src=None, window=None):
    require((grid, threads, wave_size, lds_bytes) == (48, 128, 32, 49152), "unsupported launch")
    require((src is None) != (window is None), "specify one template")
    require(sha(FIXTURE) == SOURCE, "parent drift")
    train = load(
        "resource_v1.json", "621dbea980a9d5323672750e469d83ca82350445a4683c7c3fe32504c7cedf38"
    )
    held = load(
        "blind_v1.json", "c18708ef1d04c43da6b0b5c90a7048d85f9ca6331b8d51a9d1a3e498fb3d3d42"
    )["rows"]
    if src is not None:
        from . import cross

        if ".Lsteady130" in src:
            for k in cross.CUTS:
                if src == cross.generate(k):
                    record = load(
                        "cross_v1.json",
                        "1936ad7bbde7b029283d6d9b9ca635fc851057bf177818204dc6885f160a77c5",
                    )["prefix" + k]
                    require(
                        record["stable"] and record["error"] <= 0.02,
                        "cross-iteration estimate outside tolerance",
                    )
                    return dict(
                        unit="sclk/TileK",
                        method="four different cuts",
                        value=cross.core(src),
                        cut=k,
                        validation_error=record["error"],
                    )
        prediction = execution.core(src)
        name = next(
            f"prefix{k}"
            for k in range(10)
            if src in (execution.schedule(k), execution.schedule(k, True))
        )
        require(train[name]["stable"] and held[name]["stable"], "unstable cut")
        require(held[name]["error"] <= 0.02, "unverified cut")
        return dict(
            unit="sclk/TileK",
            method="four-slot estimate",
            value=prediction,
            cut=name,
            validation_error=held[name]["error"],
        )
    phases = load(
        "phase_v1.json", "2c235dc8c99a6ebae34c7ab2fc0b52382a6cd0a1077bd8c6c26e21b099bbfaca"
    )
    if window in phases:
        row = phases[window]
        require(row["stable"], "unstable sync path")
        return dict(
            unit="sclk/loop",
            method="phase-checked measurement",
            value=row["reference"],
            pad_slopes=row["slopes"],
        )
    require(window in train or window in held, "unverified instruction window")
    if window in train and not window.startswith("prefix"):
        v = train[window]
        require(v["stable"], "unstable measurement")
        return dict(
            unit="sclk/loop",
            method="measured window",
            value=v["sclk"],
            span=v["span"],
            trace_stable=v["trace_stable"],
        )
    v = held[window]
    require(v["stable"] and v["error"] <= 0.02 and v["family"] != "gemm", "unverified window")
    return dict(
        unit="sclk/loop",
        method="independent estimate",
        value=execution.window(window),
        validation_error=v["error"],
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--kernel", type=Path)
    group.add_argument("--window")
    a = ap.parse_args()
    try:
        value = estimate(
            grid=48,
            threads=128,
            wave_size=32,
            lds_bytes=49152,
            src=a.kernel.read_text() if a.kernel else None,
            window=a.window,
        )
    except ValueError as e:
        ap.error(str(e))
    print(json.dumps(value, indent=2))


if __name__ == "__main__":
    main()
