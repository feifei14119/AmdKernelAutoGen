"""Isolated LLVM build and external evaluator protocol."""

import json
import math
import os
import re
import subprocess
from pathlib import Path

from .core import event, new, require, save, sha
from ttrace_tools import capture_command, decode

ROCM = Path(os.getenv("ROCM_PATH", "/opt/rocm")).resolve()


def run(folder, cmd):
    args = list(map(str, cmd))
    env = dict(os.environ, TMPDIR=str(folder), HSA_USE_SVM="0", PYTHONDONTWRITEBYTECODE="1")
    result = subprocess.run(
        args, cwd=folder, env=env, text=True, capture_output=True, timeout=180, check=False
    )
    event(folder, "command", argv=args, rc=result.returncode)
    with (folder / "commands.log").open("a") as f:
        f.write(result.stdout + "\n" + result.stderr + "\n")
    require(result.returncode == 0, f"{args[0]} failed: {result.stderr[-800:]}")
    return result.stdout


def build(directory, source, symbol, order):
    directory = new(directory)
    tool = ROCM / "llvm/bin"
    (directory / "kernel.s").write_text(source)
    version = run(directory, [tool / "clang", "--version"])
    run(
        directory,
        [
            tool / "clang",
            "-target",
            "amdgcn-amd-amdhsa",
            "-mcpu=gfx1100",
            "-c",
            "kernel.s",
            "-o",
            "kernel.o",
        ],
    )
    run(directory, [tool / "ld.lld", "-shared", "kernel.o", "-o", "kernel.co"])
    co = directory / "kernel.co"
    identity = inspect_binary(directory, co, symbol, order)
    identity.update(source=sha(directory / "kernel.s"), assembler=version)
    save(directory / "build.json", identity)
    co.chmod(0o444)
    return identity


def inspect_binary(directory, co, symbol, order):
    """Check an already linked CO, writing evidence only to the audit directory."""
    tool = ROCM / "llvm/bin"
    asm = run(directory, [tool / "llvm-objdump", "--mcpu=gfx1100", "-d", co])
    from .depctr import binary
    meta = run(directory, [tool / "llvm-readelf", "-n", co])
    binary(asm, symbol, metadata=meta)
    (directory / "kernel.isa").write_text(asm)
    (directory / "metadata.txt").write_text(meta)
    require(
        f"<{symbol}>:" in asm
        and "amdgcn-amd-amdhsa--gfx1100" in meta
        and re.search(r"\.name:\s+" + re.escape(symbol) + r"\s", meta)
        and re.search(r"\.wavefront_size:\s+32\b", meta),
        "wrong symbol, architecture or wave size",
    )
    pcs = []
    for line in asm.splitlines():
        m = re.match(r"\s*(\S.*?)\s*// ([0-9A-Fa-f]+):\s*([0-9A-F ]+)", line)
        if m:
            pcs.append({"asm": m[1], "pc": int(m[2], 16), "encoding": m[3].strip()})
    require(len(pcs) == len(order), f"unmapped instructions: {len(pcs)} != {len(order)}")
    for row, i in zip(pcs, order):
        row["id"] = i
    return dict(co=sha(co), metadata=sha(directory / "metadata.txt"), pcs=pcs)


def check_binary(original, candidate, fixes):
    require(original["metadata"] == candidate["metadata"], "metadata changed")
    for row in candidate["pcs"]:
        if row["id"] in fixes:
            require(row["asm"].split() == fixes[row["id"]].split(), "unexpected wait encoding")
        else:
            require(
                original["pcs"][row["id"]]["encoding"] == row["encoding"],
                f"unexpected encoding change for {row['id']}",
            )


class External:
    """Trusted executable prints one JSON record, including hash of loaded bytes."""

    def __init__(self, host, symbol, device, directory, workload):
        self.host = Path(host).resolve()
        self.identity = sha(self.host)
        self.symbol, self.device = symbol, device
        self.directory = directory
        self.workload = workload

    def call(self, mode, co, repeats, pcs=None):
        expected = sha(co)
        require(sha(self.host) == self.identity and repeats > 0, "host changed or invalid repeats")
        args = [self.host, mode, co, self.symbol, repeats, self.device]
        if mode == "trace":
            args = capture_command(
                ROCM / "bin/rocprofv3", args, symbol=self.symbol,
                directory=self.directory / "att", decoder=os.getenv("AMDGPU_ATT_DECODER_DIR", str(ROCM / "lib")),
                simd=0, cu=1, first=3, last=3,
            )
        out = run(self.directory, args)
        records = [line for line in out.splitlines() if line.startswith("{")]
        require(records, "missing evaluator result")
        data = json.loads(records[-1])
        require(
            data["co_sha256"] == expected == sha(co)
            and data["symbol"] == self.symbol
            and data["mode"] == mode
            and data["target"].split(":")[0] == "gfx1100"
            and data["device"] == self.device,
            "evaluator identity mismatch",
        )
        if mode == "verify":
            require(
                data["verified"] == self.workload and self.workload > 0, "incomplete verification"
            )
        if mode == "trace":
            data["trace"] = decode(self.directory / "att", pcs, self.symbol)
        return data

    def verify(self, co):
        return self.call("verify", co, 1)

    def capture(self, co, pcs):
        return self.call("trace", co, 1, pcs)

    def measure(self, co, repeats):
        value = self.call("bench", co, repeats)["latency_us"]
        require(math.isfinite(value) and value > 0, "invalid time")
        return value
