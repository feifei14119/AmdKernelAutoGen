"""Repeated, single-binary dual-clock panels with separate policy evidence."""
from contextlib import nullcontext
import json
import os
import re
import subprocess
import time

from . import operating_point as op
from .common import CORE, require, sha

ORDER = ("standard", "auto", "auto", "standard", "standard", "auto")
SCHEMA = "gfx1100-clock-pair/1"


def hip_pci(bdf):
    require(re.fullmatch(r"[0-9a-f]{4}:[0-9a-f]{2}:[01][0-9a-f]\.0", bdf), "require PCI function 0")
    return ":".join(str(int(x, 16)) for x in bdf[:-2].split(":"))


def snapshot(ctx, path):
    ctx.healthy()
    fclk = (path / "pp_dpm_fclk").read_text()
    return dict(monotonic_ns=time.monotonic_ns(), state=ctx.state(),
                mode=(path / "power_dpm_force_performance_level").read_text().strip(),
                gfx_mhz=ctx.sensor(1), mem_mhz=ctx.sensor(2), fclk_table=fclk,
                busy_percent=int((path / "gpu_busy_percent").read_text()))


def replay(directory, panel):
    require(panel["schema"] == SCHEMA and len(panel["runs"]) == len(ORDER), "incomplete panel")
    target = panel["standard_mhz"]
    require(type(target) is int and target > 0 and panel["source_sha256"] == sha(op.SOURCE),
            "invalid request or source")
    pci = hip_pci(panel["pci"])
    records = []
    last = 0
    for i, (mode, run) in enumerate(zip(ORDER, panel["runs"], strict=True)):
        active = int(mode == "standard")
        require(run["policy"] == mode and run["requested_mhz"] == (target if active else None),
                "wrong request")
        for label, state in (("before", active), ("after", active), ("released", 0)):
            snap = run[label]
            require(snap["state"] == state and snap["mode"] == ("profile_standard" if state else "auto")
                    and snap["monotonic_ns"] > last, "wrong state or chronology")
            last = snap["monotonic_ns"]
        raw = directory / f"windows{i}.txt"
        require(sha(raw) == run["raw_sha256"], "raw digest")
        data = op.parse(raw.read_text().splitlines(), panel["binary_sha256"])
        require(data["pci"] == pci, "HIP device mismatch")
        records.append(data)
    return records


def collect(directory, pci, mhz):
    from clock_control import check_temperature, device, standard, supervise, interruptible
    import ctypes as ct

    hip_pci(pci)
    hip = ct.CDLL(str(CORE / "lib/libamdhip64.so"))
    address = ct.create_string_buffer(32)
    require(hip.hipInit(0) == 0 and hip.hipDeviceGetPCIBusId(address, 32, 0) == 0
            and address.value.decode().lower() == pci, "HIP device 0 must match PCI address")
    exe = directory / "operating_point"
    subprocess.run([CORE / "bin/hipcc", "--offload-arch=gfx1100", "-O2", op.SOURCE, "-o", exe],
                   check=True)
    panel = dict(schema=SCHEMA, pci=pci, standard_mhz=mhz, source_sha256=sha(op.SOURCE),
                 binary_sha256=sha(exe), runs=[], kernel=os.uname().release)
    with interruptible(), device(pci) as (ctx, path):
        require(ctx.sensor(8) == mhz and mhz > 0, "unsupported STANDARD frequency")
        for i, policy in enumerate(ORDER):
            check_temperature(path)
            require(snapshot(ctx, path)["mode"] == "auto" and ctx.state() == 0, "device policy busy")
            require(sha(exe) == panel["binary_sha256"], "binary changed")
            raw = directory / f"windows{i}.txt"
            target = mhz if policy == "standard" else None
            try:
                with standard(ctx, target) if target else nullcontext():
                    before = snapshot(ctx, path)
                    with raw.open("x") as out:
                        rc = supervise(ctx, path, [exe], 30, state=int(bool(target)), stdout=out)
                    after = snapshot(ctx, path)
            finally:
                released = snapshot(ctx, path)
                require(released["mode"] == "auto" and released["state"] == 0, "policy release failed")
            require(rc == 0, "probe failed")
            require(op.parse(raw.read_text().splitlines(), panel["binary_sha256"])["pci"]
                    == hip_pci(pci), "HIP device mismatch")
            panel["runs"].append(dict(policy=policy, requested_mhz=target, before=before,
                                      after=after, released=released, raw_sha256=sha(raw)))
            (directory / f"state{i}.json").write_text(json.dumps(panel["runs"][-1]))
    replay(directory, panel)
    return panel
