"""Verify raw dispatches and reduce clocks. ATT is never a shader feature."""

import argparse
import itertools
import json
import lzma
from pathlib import Path
from statistics import median

from . import resource_probe as rp
from .clock_model import BASE, delta, read_frames, require, stats
from .clock_probe import FIXTURE, SOURCE, sha

ARCHIVE = Path(__file__).parent / "results" / "resource_v1.json.xz"


def trace(p, kind, n):
    obj = json.loads(p.read_text())
    wave = obj["wave"]
    ins = wave["instructions"]
    require(
        obj["num_stitched"] == obj["num_insts"] == len(ins)
        and wave["cu"] == 1
        and wave["simd"] == 0,
        "incomplete trace",
    )
    code = {
        r[2]: r[0].replace("v_add_f32_e32", "v_add_f32")
        for r in json.loads((p.parent / "code.json").read_text())["code"]
    }
    events = [(code[line], t + s) for t, _, s, _, line in ins]
    marks = [
        (i, op.split()[1]) for i, (op, t) in enumerate(events) if op.startswith("s_getreg_b32")
    ]
    require([r for i, r in marks] == ["s34,", "s40,"], "wrong markers")
    body = events[marks[0][0] + 1 : marks[1][0]]
    if kind == "light":
        times = [t for op, t in body if op.startswith("v_wmma_f32_16x16x16_f16 ")]
        require(len(times) == 18 * n, "wrong matrix count")
        periods = times[::18]
    else:
        expected = list(rp.ops(kind))
        width = len(expected) + 3
        require(len(body) == n * width + 1, "loop count")
        for i in range(n):
            row = [op for op, t in body[i * width : (i + 1) * width]]
            require(
                row[:-3] == expected and row[-1].startswith("s_cbranch_scc1 "),
                f"wrong order {kind} {row}",
            )
        times = [t for op, t in body[:-1]]
        periods = times[width - 4 :: width]
    require(
        len(periods) == n and all(a < b for a, b in itertools.pairwise(periods)),
        "bad iteration times",
    )
    return dict(se=obj["name"], sha=sha(p), times=times, periods=periods)


def compact(f):
    stats([f], "light")
    return dict(
        us=f["us"],
        cycles=[delta(r[8], r[2]) for r in f["waves"]],
        realtime=[((r[11] << 32) + r[10] - (r[1] << 32) - r[0]) % 2**64 for r in f["waves"]],
    )


def collect(root, config=rp.configs):
    require(sha(FIXTURE) == SOURCE and sha(root / "kernel.co") == BASE, "parent")
    cases = {}
    for kind, k, n, text in config():
        name = f"{kind}-{k}-{n}"
        d = root / name
        require((d / "kernel.s").read_text() == text and name not in cases, "source drift")
        row = dict(
            co=sha(d / "kernel.co"),
            source=sha(d / "kernel.s"),
            plain=[compact(f) for f in read_frames(d / "plain", 10)],
        )
        if n in (32, 36):
            att = d / "att0"
            ui = list(att.glob("ui_output_agent_*_dispatch_*"))
            require(
                len(ui) == 1
                and ui[0].name.endswith("_dispatch_5")
                and row["co"] in {sha(p) for p in att.rglob("*.out")},
                "wrong dispatch",
            )
            row["traced"] = compact(read_frames(att / "timers", 1)[0])
            row["att"] = [trace(p, kind, n) for p in sorted(ui[0].glob("se*_wv*.json"))]
        cases[name] = row
    return dict(
        parent=BASE,
        fixture=SOURCE,
        host=sha(root / "host"),
        schema="gfx1100-resource/1",
        cases=cases,
    )


def measure(raw, config=rp.configs):
    import hashlib

    require(
        raw["schema"] == "gfx1100-resource/1"
        and raw["parent"] == BASE
        and raw["fixture"] == SOURCE,
        "fixture",
    )
    groups = {}
    for kind, k, n, text in config():
        key = f"prefix{k}" if kind == "light" else kind
        r = raw["cases"][f"{kind}-{k}-{n}"]
        require(
            hashlib.sha256(text.encode()).hexdigest() == r["source"] and len(r["plain"]) == 10,
            "source or batches",
        )
        for f in r["plain"] + ([r["traced"]] if n in (32, 36) else []):
            require(
                len(f["cycles"]) == len(f["realtime"]) == 192
                and min(f["cycles"]) > 0
                and max(f["cycles"]) < 2**19
                and min(f["realtime"]) > 0
                and max(f["realtime"]) < 10000,
                "wave clocks",
            )
        groups.setdefault(key, []).append(r)
    result = {}
    for key, rows in groups.items():
        a, b, c = rows
        n = 36 if key.startswith("prefix") else 32
        require(
            [t["se"] for t in b["att"]] == [f"SE{i}" for i in range(6)]
            and all(len(t["periods"]) == n for t in b["att"]),
            "SE or rounds",
        )
        x, y, z = [[median(f["cycles"]) for f in r["plain"][3:]] for r in rows]
        samples = [(hi - lo) / 32 for lo, hi in zip(x, z)]
        s = median(samples)
        require(s > 0, "invalid slope")
        drift = max(abs(t / s - 1) for t in samples)
        err = abs((median(x) + median(z)) / 2 / median(y) - 1)
        change = median(b["traced"]["cycles"]) / median(y) - 1
        gaps = [j - i for t in b["att"] for i, j in itertools.pairwise(t["periods"][4:-4])]
        result[key] = dict(
            sclk=s,
            span=[min(samples), max(samples)],
            drift=drift,
            mid_error=err,
            trace_drift=change,
            att_ticks=median(gaps),
            stable=drift <= 0.02 and err <= 0.02,
            trace_stable=abs(change) <= 0.02,
        )
    return result


def read(path=ARCHIVE):
    if path.resolve() == ARCHIVE.resolve():
        require(
            sha(path) == "4940b7b4c1141b60454396a1aac61a09fd626bf6aa6cd992e5d1d0c42a978f8f",
            "resource archive changed",
        )
    for name, digest in {
        "cross_v1.json.xz": "fd950c2a6a8de11c30a759dd496aee153669e72312221371a880d024ed23ec2f",
        "phase_v1.json.xz": "6c73e667c97be1af31bccee0a16f41909570a9805584b1cf5c0bcf9ef16ca4aa",
    }.items():
        if path.resolve() == ARCHIVE.with_name(name).resolve():
            require(sha(path) == digest, "cross or phase evidence drift")
    with lzma.open(path) as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", type=Path)
    ap.add_argument("--archive", type=Path, default=ARCHIVE)
    a = ap.parse_args()
    if a.collect:
        raw = collect(a.collect)
        measure(raw)
        with a.archive.open("xb") as f:
            f.write(lzma.compress(json.dumps(raw, separators=(",", ":")).encode()))
    print(json.dumps(measure(read(a.archive)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
