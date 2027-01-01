#!/usr/bin/env python3
"""Sample gfx1100 socket power at idle and under a VALU load.

The reference power is the driver's PPT0 socket limit, not a datasheet guess.
amd-smi static supplies that limit. Live watts come from hwmon power1_average
when the file can be read, otherwise from amd-smi metric socket_power.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(ROOT, ".build")


def tool(name: str) -> str:
    rocm = os.environ.get("ROCM_PATH", "/opt/rocm")
    for path in (os.path.join(rocm, "bin", name), shutil.which(name) or ""):
        if path and os.access(path, os.X_OK):
            return path
    raise SystemExit(f"cannot find {name}")


def kfd_bdf() -> tuple[str, str]:
    root = "/sys/class/kfd/kfd/topology/nodes"
    for ndir in sorted(glob.glob(os.path.join(root, "*"))):
        props = {}
        path = os.path.join(ndir, "properties")
        try:
            lines = open(path, encoding="utf-8")
        except OSError:
            continue
        for line in lines:
            parts = line.split(None, 1)
            if len(parts) == 2:
                props[parts[0]] = parts[1].strip()
        if props.get("gfx_target_version") != "110000":
            continue
        loc = int(props["location_id"])
        dom = int(props.get("domain", "0"))
        bdf = f"{dom:04x}:{(loc >> 8) & 0xFF:02x}:{(loc >> 3) & 0x1F:02x}.{loc & 7}"
        return bdf, path
    raise SystemExit("no gfx1100 KFD node")


def read_uw(path: str):
    try:
        return int(open(path, encoding="utf-8").read().strip()) / 1e6
    except OSError:
        return None


def hwmon_sample(bdf: str) -> dict:
    dev = f"/sys/bus/pci/devices/{bdf}/hwmon"
    dirs = sorted(glob.glob(os.path.join(dev, "hwmon*")))
    if not dirs:
        return {}
    base = dirs[0]
    out = {"source": base}
    watts = read_uw(os.path.join(base, "power1_average"))
    if watts is not None:
        out["watts"] = watts
    for name, key in (("power1_cap", "cap"), ("power1_cap_default", "cap_default"),
                      ("power1_cap_max", "cap_max"), ("power1_cap_min", "cap_min")):
        val = read_uw(os.path.join(base, name))
        if val is not None:
            out[key] = val
    return out


def smi_json(args: list[str]) -> dict:
    proc = subprocess.run([tool("amd-smi"), *args, "--json"], capture_output=True, text=True, timeout=8)
    if proc.returncode != 0 or not proc.stdout.strip():
        return {}
    data = json.loads(proc.stdout)
    gpus = data.get("gpu_data", data if isinstance(data, list) else [])
    return gpus[0] if gpus else {}


def smi_val(obj, *keys):
    cur = obj
    for key in keys:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    if isinstance(cur, dict) and "value" in cur:
        cur = cur["value"]
    return None if cur in ("N/A", None) else cur


def sample(bdf: str) -> dict:
    hw = hwmon_sample(bdf)
    if "watts" in hw:
        return {"watts": hw["watts"], "source": "hwmon " + hw["source"], "sclk": None}
    gpu = smi_json(["metric", "-g", "0"])
    watts = smi_val(gpu, "power", "socket_power")
    sclk = smi_val(gpu, "clock", "gfx_0", "clk")
    return {"watts": float(watts) if isinstance(watts, (int, float)) else None,
            "sclk": float(sclk) if isinstance(sclk, (int, float)) else None,
            "source": "amd-smi metric -g 0"}


def limits(bdf: str) -> dict:
    hw = hwmon_sample(bdf)
    gpu = smi_json(["static", "-g", "0"])
    ppt = smi_val(gpu, "limit", "ppt0", "socket_power_limit")
    ppt_max = smi_val(gpu, "limit", "ppt0", "max_power_limit")
    ppt_min = smi_val(gpu, "limit", "ppt0", "min_power_limit")
    return {
        "socket_w": float(ppt) if isinstance(ppt, (int, float)) else hw.get("cap"),
        "max_w": float(ppt_max) if isinstance(ppt_max, (int, float)) else hw.get("cap_max"),
        "min_w": float(ppt_min) if isinstance(ppt_min, (int, float)) else hw.get("cap_min"),
        "source": "amd-smi static -g 0 limit.ppt0" if isinstance(ppt, (int, float)) else "hwmon power1_cap",
    }


def stats(rows: list[dict]) -> dict:
    vals = [r["watts"] for r in rows if isinstance(r.get("watts"), (int, float))]
    if not vals:
        return {"n": 0, "avg": None, "max": None, "min": None}
    return {"n": len(vals), "avg": sum(vals) / len(vals), "max": max(vals), "min": min(vals)}


def pct(watts, limit) -> str:
    if watts is None or not limit:
        return "-"
    return f"{100.0 * watts / limit:.1f}%"


def main() -> int:
    bdf, kfd_path = kfd_bdf()
    cap = limits(bdf)
    os.makedirs(BUILD, exist_ok=True)
    exe = os.path.join(BUILD, "load")
    proc = subprocess.run([tool("hipcc"), "-O3", "--offload-arch=gfx1100", "-mno-wavefrontsize64",
                           os.path.join(ROOT, "load.hip"), "-o", exe], capture_output=True, text=True)
    if proc.returncode:
        raise SystemExit(proc.stderr)
    env = os.environ.copy()
    env["HIP_VISIBLE_DEVICES"] = env.get("HIP_VISIBLE_DEVICES", "0")
    idle = []
    for _ in range(3):
        idle.append(sample(bdf))
        time.sleep(0.3)
    load_proc = subprocess.Popen([exe], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    load = []
    while load_proc.poll() is None:
        load.append(sample(bdf))
        time.sleep(0.25)
    out, err = load_proc.communicate()
    if load_proc.returncode:
        raise SystemExit(err or out)
    idle_s, load_s = stats(idle), stats(load)
    print(f"gfx1100  BDF {bdf}")
    print(f"KFD: {kfd_path}")
    print(f"PPT socket limit {cap['socket_w']} W    range {cap['min_w']} .. {cap['max_w']} W")
    print(f"source: {cap['source']}")
    print("This limit is the theoretical board power used for the comparison.")
    print()
    print(f"{'state':<8} {'n':>3} {'min':>8} {'avg':>8} {'max':>8} {'%socket':>8} {'%max':>8}")
    for name, st in (("idle", idle_s), ("load", load_s)):
        print(f"{name:<8} {st['n']:3} {st['min'] or 0:8.1f} {st['avg'] or 0:8.1f} {st['max'] or 0:8.1f} "
              f"{pct(st['max'], cap['socket_w']):>8} {pct(st['max'], cap['max_w']):>8}")
    print()
    print("samples:")
    for row in idle:
        print(f"  idle  {row['watts']} W  sclk {row['sclk']}  {row['source']}")
    for row in load:
        print(f"  load  {row['watts']} W  sclk {row['sclk']}  {row['source']}")
    print()
    print("Load is a full-chip v_fma_f32 kernel, about 3 seconds. %socket uses the max sample.")
    if out.strip():
        print(out.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
