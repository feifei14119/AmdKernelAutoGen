"""Paired clock experiment for verified GEMM BK32 two-slot offline proposals."""

import argparse
import fcntl
import json
import os
import re
import subprocess
from pathlib import Path
from statistics import linear_regression, median

from asm_opt.frontend import parse
from . import core


def expand(source):
    p = parse(source)
    text = p.render(list(range(len(p.code))), {0: p.code[0].text})
    labels = re.findall(r"^(\.L(?:pair|done)\d+):$", text, re.M)
    core.require(
        len(labels) == 2 and labels[0].startswith(".Lpair") and labels[1].startswith(".Ldone"),
        "expected one pair loop",
    )
    for marker in (
        ".amdhsa_next_free_sgpr 32",
        ".sgpr_count: 32",
        ".vgpr_count: 248",
        ".group_segment_fixed_size: 24576",
        "    s_waitcnt_vscnt",
        "    s_lshr_b32 s18, s12, 5",
    ):
        core.require(text.count(marker) == 1, marker)
    return text, labels


def loop_bytes(co):
    isa = subprocess.check_output(
        [core.LLVM / "llvm-objdump", "-d", "--mcpu=gfx1100", co], text=True
    )
    co.with_suffix(".isa").write_text(isa)

    starts = []
    for pc, imm in re.findall(r"s_branch\s+\d+.*?// ([0-9A-Fa-f]+): BFA0([0-9A-Fa-f]{4}) ", isa):
        delta = int(imm, 16)
        if 0x8000 <= delta < 0xFFC0 and not starts:
            end = int(pc, 16) + 4
            starts.append((end + 4 * (delta - 65536), end))
    core.require(len(starts) == 1, "ambiguous loop backedge")
    start, end = starts[0]
    ops = [
        words.strip()
        for pc, words in re.findall(r"// ([0-9A-Fa-f]+): ([0-9A-F ]+)", isa)
        if start <= int(pc, 16) < end
    ]
    core.require(sum(len(x.split()) for x in ops) * 4 == end - start, "incomplete disassembly")
    return start, ops


def collect(bundle, directory, ids, trace, offsets=(0,)):
    directory.mkdir()
    pred = bundle / "predictions.json"
    table = json.loads(pred.read_text())["rows"]
    sources = {}
    for key in ids:
        rows = [r for r in table if r["id"].startswith(key)]
        core.require(key and len(rows) == 1, "ambiguous or absent id")
        row = rows[0]
        path = (bundle / row["source"]).resolve()
        core.require(
            path.is_relative_to(bundle) and core.sha(path) == row["source_sha256"],
            "source mismatch",
        )
        src = path.read_text()
        core.require("_32K_2buff_" in src and row["id"] not in sources, "wrong layout or duplicate")
        sources[row["id"]] = (row, src, *expand(src))
    subprocess.run(
        [
            core.CORE / "bin/hipcc",
            "-O2",
            "--offload-arch=gfx1100",
            Path(__file__).with_name("clock_host.cpp"),
            "-o",
            directory / "host",
        ],
        check=True,
    )
    report = dict(
        predictions=core.sha(pred),
        host=core.sha(directory / "host"),
        provider=core.sha(Path(__file__)),
        core=core.sha(Path(core.__file__)),
        rows=[],
    )
    references = {}
    for offset in offsets:
        for key, (row, source, expanded, labels) in sources.items():
            text = expanded.replace(
                labels[0] + ":", "    s_nop 0\n" * (offset // 4) + labels[0] + ":"
            )
            d = directory / (key + f"-{offset}")
            d.mkdir()
            (d / "host").symlink_to(directory / "host")
            original = core.build(d, text if offset else source)
            pc, words = loop_bytes(original)
            if key not in references:
                references[key] = (pc - offset, words)
            core.require(references[key] == (pc - offset, words), "padding changed loop")
            samples = {}
            for n in range(20, 61, 8) if len(offsets) == 1 else (20, 52):
                core.run(d, n, text, labels, trace)
                folder = d / f"light-0-{n}"
                co = core.sha(folder / "kernel.co")
                if n == 20:
                    pc2, words2 = loop_bytes(folder / "kernel.co")
                    core.require(pc2 == pc and words2 == words, "instrumentation changed loop")
                else:
                    core.require(co == samples[20]["co"], "instrumented CO drift")
                lines = (folder / "plain").read_text().splitlines()
                original_us = [json.loads(line)["original_us"] for line in lines[:10]]
                (folder / "timers").write_text("\n".join(lines[10:]))
                frames = core.read_frames(folder / "timers", 10)[3:]
                obs = dict(
                    co=co,
                    original_us=median(original_us[3:]),
                    events=original_us,
                    plain_sha=core.sha(folder / "plain"),
                    **core.stats(frames),
                    repeats=[core.stats([f]) for f in frames],
                )
                if trace:
                    att = folder / "att0"
                    core.require(co in {core.sha(f) for f in att.rglob("*.out")}, "ATT CO mismatch")
                    traces = [core.decode(f, n) for f in sorted(att.rglob("se*_wv*.json"))]
                    core.require([t["se"] for t in traces] == [f"SE{i}" for i in range(6)], "SEs")
                    obs.update(
                        traces=traces, traced=core.stats(core.read_frames(att / "timers", 1))
                    )
                samples[n] = obs

            def slope(field):
                return linear_regression(
                    [32 * n for n in samples], [s[field] for s in samples.values()]
                ).slope

            cycles, us = slope("sclk"), slope("realtime_us")
            core.require(cycles > 0 and us > 0 and slope("original_us") > 0, "invalid slope")
            segments = [
                (samples[j]["sclk"] - samples[i]["sclk"]) / (32 * (j - i))
                for i, j in zip(samples, list(samples)[1:])
            ]
            result = dict(
                id=key,
                segments=segments,
                linearity_checked=len(segments) > 1,
                nonlinear=any(abs(x / cycles - 1) > 0.05 for x in segments)
                if len(segments) > 1
                else None,
                offset=offset,
                pc=pc,
                source=row["source_sha256"],
                original=core.sha(original),
                family=row["family"],
                predicted=row["prediction"].get("sclk_per_k"),
                original_tflops=0.884736 / slope("original_us"),
                sclk_per_k=cycles,
                us_per_k=us,
                tflops=0.884736 / us,
                samples=samples,
            )
            report["rows"].append(result)
            print(key[:8], row["family"], result["predicted"], cycles, result["tflops"], flush=True)
    (directory / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--gpu", action="store_true", required=True)
    cli.add_argument("--att", action="store_true")
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("bundle", type=Path)
    cli.add_argument("ids", nargs="+")
    cli.add_argument("--offsets", nargs="+", type=int, default=[0])
    a = cli.parse_args()
    if any(x < 0 or x > 4096 or x % 4 for x in a.offsets):
        cli.error("offsets require multiples of four bytes in [0,4096]")
    with open(f"/tmp/gfx1100-sim-{os.getuid()}.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        collect(a.bundle.resolve(), a.out.resolve(), a.ids, a.att, a.offsets)


if __name__ == "__main__":
    main()
