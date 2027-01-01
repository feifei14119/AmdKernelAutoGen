"""Hardware-only capture. Run from gfx1100 with python3 -m hw_prob.gpu_sim_prob."""

import argparse
import fcntl
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import common as core

ROOT = Path(__file__).resolve().parent


def write(path, value):
    with path.open("x") as out:
        json.dump(value, out, indent=2, allow_nan=False)


def sample(command, path):
    with path.open("x") as out:
        subprocess.run(command, stdout=out, check=True)
    return json.loads(path.read_text())


def capture(directory, kind, waves, pci=None, mhz=None):
    directory.mkdir()
    print(directory, file=sys.stderr, flush=True)
    manifest = dict(
        schema="gfx1100-gpu-sim-prob/2",
        kind=kind,
        started=datetime.now(timezone.utc).isoformat(),
        device=os.environ.get("HIP_VISIBLE_DEVICES", "default"),
        sources={
            str(p.relative_to(ROOT)): core.sha(p)
            for p in sorted(ROOT.rglob("*"))
            if p.suffix in {".py", ".hip", ".cpp", ".sh", ".s"}
            and (kind == "core" or not {"regression", "gpu_sim_validation"}.intersection(p.parts))
        },
    )
    for i in range(3 if kind == "suite" else 1):
        if kind in ("suite", "residency"):
            row = sample(["bash", ROOT / "residency/run.sh", "--json"], directory / f"lds{i}.json")
            core.require(
                row["device"]["arch"] == "gfx1100"
                and row["device"]["mp"] == 48
                and row["device"]["warp"] == 32,
                "wrong device",
            )
        if kind in ("suite", "streams"):
            row = sample(
                [
                    sys.executable,
                    "-B",
                    ROOT / "streams/probe.py",
                    "--waves",
                    str(waves),
                    "--out",
                    directory / f"att{i}",
                ],
                directory / f"trace{i}.json",
            )
            core.require(
                row["waves_per_tg"] == waves and row["arch"] == "gfx1100",
                "unexpected wave count or arch",
            )
    if kind in ("scheduling", "retirement", "release"):
        exe = directory / kind
        subprocess.run([core.CORE / "bin/hipcc", "--offload-arch=gfx1100", "-O2",
                        ROOT / (kind + ".hip"), "-o", exe], check=True)
        sample([exe], directory / (kind + ".json"))
    if kind == "clock_pair":
        from . import clock_pair
        write(directory / "clock_pair.json", clock_pair.collect(directory, pci, mhz))
    if kind == "operating_point":
        from . import operating_point

        write(directory / "operating_point.json", operating_point.collect(directory))
    if kind == "mixed_drain":
        from . import mixed_drain

        write(directory / "mixed_drain.json", mixed_drain.collect(directory))
    if kind == "scalar_window":
        from . import scalar_window

        write(directory / "scalar_window.json", scalar_window.collect(directory))
    if kind == "handoff":
        from . import handoff

        write(directory / "handoff.json", handoff.collect(directory))
    if kind == "marginal":
        from . import marginal

        write(directory / "marginal.json", marginal.collect(directory))
    if kind == "exposure":
        from . import exposure

        write(directory / "exposure.json", exposure.collect(directory))
    if kind == "drain":
        from . import drain

        write(directory / "drain.json", drain.collect(directory))
    if kind == "matrix_service":
        from . import matrix_service
        write(directory / "matrix_service.json", matrix_service.collect(directory, waves))
    if kind == "operand_layout":
        from . import operand_layout
        write(directory / "operand_layout.json", operand_layout.collect(directory, waves))
    if kind == "calibrate":
        sample(
            [sys.executable, "-B", ROOT / "streams/calibrate.py", "--out", directory / "runs"],
            directory / "streams.json",
        )
    if kind == "suite":
        from . import mixed

        mixed.collect(directory / "transfer", waves=4, att=True, pressure="transfer")
        write(
            directory / "transfer.json", json.loads((directory / "transfer/mixed.json").read_text())
        )
    if kind == "core":
        from .gpu_sim_validation import core as regression

        write(directory / "core.json", regression.collect(directory / "core"))
    manifest["files"] = {p.name: core.sha(p) for p in sorted(directory.glob("*.json"))}
    write(directory / "manifest.json", manifest)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("kind", choices=["suite", "residency", "streams", "core", "calibrate", "scheduling", "retirement", "release", "operand_layout", "drain", "exposure", "marginal", "handoff", "scalar_window", "mixed_drain", "operating_point", "clock_pair", "matrix_service"])
    cli.add_argument("--gpu", action="store_true", required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--waves", type=int, choices=[1, 2, 4, 6, 8, 12, 16])
    cli.add_argument("--pci")
    cli.add_argument("--standard-mhz", type=int)
    a = cli.parse_args()
    if a.kind == "clock_pair":
        if not a.pci or not a.standard_mhz:
            cli.error("clock_pair requires --pci and --standard-mhz")
    elif a.pci or a.standard_mhz is not None:
        cli.error("clock options require clock_pair")
    if a.kind in ("operand_layout", "matrix_service") and a.waves not in (None, 1, 2, 4):
        cli.error("matrix layout or service requires at most one wave per SIMD")
    if a.waves and a.kind not in ("streams", "operand_layout", "matrix_service"):
        cli.error("--waves only applies to streams, operand_layout and matrix_service")
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        capture(a.out.resolve(), a.kind, a.waves or (12 if a.kind == "suite" else 4), a.pci, a.standard_mhz)


if __name__ == "__main__":
    main()
