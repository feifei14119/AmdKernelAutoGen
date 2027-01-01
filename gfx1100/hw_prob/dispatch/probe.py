"""Run nine independent gfx1100 empty-module dispatch processes."""

import hashlib
import json
import math
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect():
    source = Path(__file__).resolve().with_name("bench.hip")
    compiler = Path(os.getenv("ROCM_PATH", "/opt/rocm")) / "bin/hipcc"
    env = dict(os.environ, HSA_USE_SVM="0")
    env.setdefault("HIP_VISIBLE_DEVICES", "0")
    with TemporaryDirectory() as tmp:
        co = Path(tmp) / "empty.co"
        host = Path(tmp) / "bench"
        cmd = [compiler, "--offload-arch=gfx1100", "-O2", source]
        for args in (["--genco", "-DDEVICE_KERNEL", "-o", co], ["-o", host]):
            subprocess.run([*cmd, *args], cwd=tmp, env=env, check=True, timeout=180)
        rows = [
            dict(grid=grid, threads=threads, repeats=repeats, process_medians=[])
            for grid, threads, repeats in [(1, 32, 128), (1, 32, 256), (48, 128, 256)]
        ]
        for _ in range(9):
            values = subprocess.check_output([host, co], env=env, text=True, timeout=30).split()
            for row, value in zip(rows, values, strict=True):
                time = float(value)
                if not math.isfinite(time) or time <= 0:
                    raise ValueError("invalid dispatch time")
                row["process_medians"].append(time)
        return dict(
            captured_at_utc=datetime.now(timezone.utc).isoformat(),
            source=str(source.relative_to(source.parents[3])),
            source_sha256=sha(source),
            script_sha256=sha(Path(__file__)),
            host_sha256=sha(host),
            co_sha256=sha(co),
            hip_visible_devices=env["HIP_VISIBLE_DEVICES"],
            samples=dict(
                arch="gfx1100",
                wave=32,
                mp=48,
                unit="us",
                batches=96,
                warmup=16,
                args=9,
                loader="hipModuleLoadData",
                rows=rows,
            ),
        )


if __name__ == "__main__":
    print(json.dumps(collect(), indent=2))
