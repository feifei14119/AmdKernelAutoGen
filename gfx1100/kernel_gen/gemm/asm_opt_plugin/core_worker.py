"""GEMM-specific ABI, correctness and core-only measurement protocol."""

import json
import os
import subprocess
from statistics import median

from asm_opt.core import require, sha
from asm_opt.worker import Worker
from asm_opt_plugin.baseline import RegressionCases
from asm_opt_plugin.evaluator import build_host
from asm_opt_plugin import measure_core as core


def clock_abi(b):
    """Hardware worker restrictions do not constrain search or static proof."""
    c=b.cand
    p=c["problem"]
    waves = b.pipe["waves_per_tg"]
    core.dispatch_width(waves)
    require(c["grid"] == core.WGPS and c["threads"] == 32 * waves and not any(p["padding"]) and
            p["layout"]=="rcr" and p["dtype"]=="fp16" and b.pipe["tiles"]>1
            and p["k"]*225<2**24,"unsupported clock worker geometry or input range")


def compile_hosts(folder):
    build_host(folder)
    subprocess.run(
        [
            core.ROCM / "bin/hipcc",
            "-O3",
            "--offload-arch=gfx1100",
            core.Path(core.__file__).with_suffix(".cpp"),
            "-o",
            folder / "clock",
        ],
        check=True,
    )


class Regression(RegressionCases):
    def __init__(self, stack, folder, mapping, base, device):
        b = mapping.base
        self.pipe, self.bk, self.cand = b.pipe, b.bk, b.cand
        c = self.cand
        cases = self.regression(mapping.period) + [
            x for x in self.slopes(mapping.period) if x != c["problem"]
        ]
        self.folder = folder
        worker = self.worker = Worker(
            [
                folder / "host",
                "batch",
                base,
                base,
                c["kernel_symbol"],
                c["threads"],
                c["lds"],
                device,
                *c["launch_contract"]["tile"],
            ],
            folder,
            dict(os.environ, HSA_USE_SVM="0"),
        )
        stack.callback(worker.close)
        cmd = [
            " ".join(
                map(
                    str,
                    [
                        x["m"],
                        x["n"],
                        x["k"],
                        *x["ld"],
                        x["layout"],
                        1,
                        "last" if j + 1 == len(cases) else "next",
                    ],
                )
            )
            for j, x in enumerate(cases)
        ]
        info, *records = map(json.loads, worker.request("\n".join(cmd), "READY"))
        require(
            info["base"] == info["co"] == sha(base)
            and info["index"] == device
            and len(records) == len(cases),
            "wrong baseline",
        )
        for x, row in zip(cases, records, strict=True):
            v = row["verification"]
            require(
                v["passed"]
                and v["mode"] == "full"
                and v["verified_outputs"] == v["total_outputs"] == x["m"] * x["n"]
                and v["padding_elements"] == x["m"] * x["padding"][2],
                "incomplete reference",
            )
        self.receipt = dict(
            identity=info, cases=cases, checks=records, bitwise_seeds=[0, 37]
        )

    def verify(self, co):
        require(
            not self.worker.request(str(co.relative_to(self.folder)), sha(co)),
            "unexpected verification record",
        )


class OversizedWindow(ValueError):
    """A complete, otherwise validated dispatch exceeded the clock window."""


def valid_window(elapsed, ns):
    return (type(ns) is int and 0 < ns < 250000 and 0 < elapsed < (1 << 19)
            and elapsed <= 4 * ns)


class Clock:
    def __init__(self, stack, folder, device):
        self.folder = folder
        from clock_control.lease import current
        env = os.environ.copy()
        self.auto5 = current() is None
        self.settle = False
        env.pop("GEMM_SETTLE_AUTO", None)
        env["GEMM_CPU_NEXT_INPUT"] = "1"
        env.pop("GEMM_AUTO_PCI", None)
        if self.auto5:
            env["GEMM_AUTO_PCI"] = env.get("GPU_PCI", "0000:03:00.0")
        self.worker = Worker([folder / "clock", 0, 0, device], folder, env)
        stack.callback(self.worker.close)

    def plan_next_input(self, seed):
        self.next_input = seed if self.auto5 else None

    def sample(self, row, reps, seed, offset, raw=None):
        name = row["id"]
        for ext, key in (("co", "plain_sha256"), ("clock.co", "clock_sha256")):
            require(sha(self.folder / f"{name}.{ext}") == row[key], "changed binary")
        waves = row["waves"]
        width = core.dispatch_width(waves)
        args = [
            0,
            row["kernel"],
            row["m"],
            row["n"],
            row["rotation"]["copies"],
            name + ".co",
            name + ".clock.co",
            reps,
            seed,
            offset,
            int(raw is None),
            row["k"],
            waves,
            getattr(self, "next_input", None) or 0,
        ]
        lines = self.worker.request(" ".join(map(str, args)), "DONE 0")
        if lines and lines[-1].startswith("OVERSIZED "):
            raise OversizedWindow(int(lines[-1].split()[1]))
        require(lines and lines[-1].startswith("ENVELOPE_NS "), "missing clock envelope")
        envelope = list(map(int, lines.pop().split()[1:]))
        tag, khz, warm, ms, mem = lines.pop().split()
        require(tag == "CLOCK", "missing hardware time")
        gap_us = None
        if self.auto5:
            mode, gap = lines.pop().split()
            require(mode == "AUTO5", "missing AUTO cadence")
            gap_us = int(gap)
        if raw is None:
            pairs = list(map(int, lines[0].split()))
            times, ticks = pairs[::2], pairs[1::2]
        else:
            raw.writelines(lines)
            ticks = [int(x.rsplit(",", 2)[1]) for x in lines]
            times = [int(x.rsplit(",", 1)[1]) for x in lines]
        require(len(times) == reps * width and min(times) > 0, "incomplete core coverage")
        require(len(envelope) == reps and all(
            valid_window(t, envelope[i // width]) for i, t in enumerate(times)
        ), "invalid independent dispatch envelope")
        tg = [max(times[j : j + waves]) for j in range(0, len(times), waves)]
        from clock_control.lease import current
        point = dual_clock(times, ticks, envelope, int(khz), int(warm), float(ms),
                           row["rotation"]["copies"], gap_us, waves=waves, settle=self.settle)
        if current():
            check_workpoint(point, int(mem), current()["mhz"])
        return dict(
            seed=seed,
            offset=offset,
            envelope_ns=envelope,
            mclk_after_hz=int(mem) or None,
            point=point,
            p50=median(tg),
            dispatch=[median(tg[i : i + 48]) for i in range(0, len(tg), 48)],
        )


def check_workpoint(point, memory_hz, target):
    # The real-time envelope includes the two clock reads. This secondary
    # check has more slack than the manager's direct DPM readback.
    require(abs(point["effective_mhz"] - target["sclk"]) <= .05 * target["sclk"],
            f"effective core clock outside lock band: {point['effective_mhz']} MHz")
    require(abs(memory_hz / 1e6 - target["mclk"]) <= .02 * target["mclk"],
            f"memory clock outside lock band: {memory_hz} Hz")


def dual_clock(times, ticks, envelope, khz, warmed, warm_ms, copies, gap_us=None, *, waves=4, settle=False):
    """Pair inner cycles with outer device ticks per wave before aggregation."""
    import math
    require(type(khz) is int and 0 < khz <= 1000000 and
            type(warmed) is int and warmed >= max(128, copies) and warmed % copies == 0
            and math.isfinite(warm_ms) and warm_ms > 0
            and (not settle and warm_ms >= 40 if gap_us is None else
                 type(gap_us) is int and gap_us >= 5000 and (warm_ms >= 40 if settle else warmed-copies < 128)), "invalid warmup or tick rate")
    width = core.dispatch_width(waves)
    require(len(times) == len(ticks) == width * len(envelope) > 0, "dual clock coverage")
    ns = [t * 1e6 / khz for t in ticks]
    require(all(type(t) is int and 0 < t < 2**19 and
                0 < c <= 4 * n and n <= envelope[i // width] + 1e6 / khz
                for i, (c, t, n) in enumerate(zip(times, ticks, ns))), "bad device ticks")
    freq = [c * 1000 / n for c, n in zip(times, ns)]
    return dict(khz=khz, warmed=warmed, warm_ms=warm_ms, copies=copies,
                **({"gap_us":gap_us} if gap_us is not None else {}),
                **({"settle_ms": 40} if settle else {}),
                effective_mhz=median(freq),
                dispatch_mhz=[median(freq[i:i+width]) for i in range(0, len(freq), width)],
                outer_ns=median(max(ns[i:i+waves]) for i in range(0, len(ns), waves)))
