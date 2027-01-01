"""Build outside S3_asm/. A single host process times both verified modules."""

import json
import os
import random
import statistics
import subprocess
from pathlib import Path

from ttrace_tools import capture_command
from asm_opt.comparison import compare
from asm_opt.core import digest, event, require, sha
from asm_opt.harness import ROCM, run

from asm_opt_plugin.diagnostics import checked_trace


def build_host(directory):
    host = directory / "host"
    src = Path(__file__).with_name("host.cpp")
    run(
        directory,
        [
            ROCM / "bin/hipcc",
            "-std=c++17",
            "-O2",
            "--offload-arch=gfx1100",
            src,
            "-lamd_comgr",
            "-lcrypto",
            "-o",
            host,
        ],
    )
    return host


class Evaluator:
    def __init__(self, mapping, host, path, device=0):
        self.mapping = mapping
        self.base = mapping.base
        self.host = host
        self.path = path
        self.identity = sha(host)
        self.device = device
        self.verified = {}

    def _call(self, mode, co, cases, repeats=1, sequence="0"):
        c = self.base.cand
        key = sha(co)
        original = sha(self.base.co)
        require(
            original == self.base.gap["code_object_sha256"] and sha(self.host) == self.identity,
            "host or baseline drift",
        )
        if mode != "verify":
            for case in cases:
                require(
                    all(digest(case) in self.verified.get(h, set()) for h in [original, key]),
                    "unverified CO or shape",
                )
        args = [
            self.host,
            mode,
            self.base.co,
            co,
            c["kernel_symbol"],
            c["threads"],
            c["lds"],
            self.device,
            *c["launch_contract"]["tile"],
        ]
        if mode == "trace":
            args = capture_command(
                ROCM / "bin/rocprofv3", args, symbol=c["kernel_symbol"],
                directory=self.path / "att", decoder=os.getenv("AMDGPU_ATT_DECODER_DIR", str(ROCM / "lib")),
                simd=0, cu=1, first=3, last=3, mask="0x3f",
            )
        lines = []
        for x in cases:
            require(self.base.case(x["m"], x["n"], x["k"], x["padding"]) == x, "invalid shape")
            lines.append(
                " ".join(
                    map(str, [x["m"], x["n"], x["k"], *x["ld"], x["layout"], repeats, sequence])
                )
            )
        args = list(map(str, args))
        proc = subprocess.run(
            args,
            input="\n".join(lines) + "\n",
            text=True,
            capture_output=True,
            timeout=180,
            cwd=self.path,
            env=dict(os.environ, HSA_USE_SVM="0", TMPDIR=str(self.path)),
            check=False,
        )
        event(self.path, mode, args=args, stdin=lines, rc=proc.returncode)
        with (self.path / (mode + ".log")).open("a") as f:
            f.write(proc.stdout + "\n" + proc.stderr)
        require(proc.returncode == 0, mode + " failed " + proc.stderr[-500:])
        records = [json.loads(s) for s in proc.stdout.splitlines() if s.startswith(("{", "[["))]
        info = records.pop(0)
        require(
            info["co"] == key == sha(co)
            and info["base"] == original
            and info["index"] == self.device
            and info["compiled"] == self.base.gap["compiled"]
            and info["arch"].split(":")[0] == "gfx1100"
            and self.base.gap["device"].startswith(info["device"])
            and len(records) == len(cases),
            "identity mismatch",
        )
        return info, records

    def verify(self, co):
        b = self.base
        cases = b.regression(self.mapping.period) + [
            x for x in b.slopes(self.mapping.period) if x != b.cand["problem"]
        ]
        info, records = self._call("verify", co, cases)
        for case, row in zip(cases, records, strict=True):
            v = row["verification"]
            require(
                v["mode"] == "full"
                and v["passed"]
                and v["verified_outputs"] == case["m"] * case["n"]
                and v["padding_elements"] == case["padding"][2] * case["m"],
                "missing output verification",
            )
        # Both modules executed on every case and matched bit for bit.
        for key in (info["base"], info["co"]):
            self.verified[key] = {digest(x) for x in cases}
        return dict(
            co_sha256=info["co"],
            verified=records[0]["verification"]["verified_outputs"],
            identity=info,
            cases=cases,
            checks=records,
            bitwise_seeds=[0, 37],
        )

    def pairs(self, co, policy, repeats, seed, slopes=False):
        n = policy["confirm_pairs"]
        seq = list("01" * (n // 2) + ("0" if n % 2 else ""))
        random.Random(seed).shuffle(seq)
        cases = self.base.slopes(self.mapping.period) if slopes else [self.base.cand["problem"]]
        info, records = self._call("pairs", co, cases, repeats, "".join(seq))
        rows = [
            dict(problem=x, samples=ps, **compare(ps, policy))
            for x, ps in zip(cases, records, strict=True)
        ]
        result = dict(identity=info, sequence=seq, repeats=repeats, policy=policy, rows=rows)
        if slopes:
            counts = [x["k"] // self.base.bk for x in cases]
            for col in ["baseline_us", "candidate_us"]:
                ys = [r[col] for r in rows]
                slope, intercept = statistics.linear_regression(counts, ys)
                result[col] = dict(
                    slope_per_tile=slope,
                    intercept=intercept,
                    residuals=[
                        y - (slope * x + intercept) for x, y in zip(counts, ys, strict=True)
                    ],
                )
        return result

    def measure(self, co, repeats):
        # Generic asm_opt.confirm creates a new evaluator after validating receipts.
        if sha(co) not in self.verified:
            self.verify(co)
        return self._call("pairs", co, [self.base.cand["problem"]], repeats)[1][0][0][1]

    def capture(self, co, pcs):
        info, _ = self._call("trace", co, [self.base.cand["problem"]])
        trace = checked_trace(self.path / "att", co, self.base.cand["kernel_symbol"], pcs)
        return dict(co_sha256=info["co"], trace=trace)
