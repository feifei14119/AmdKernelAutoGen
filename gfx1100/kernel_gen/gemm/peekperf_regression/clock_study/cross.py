"""Predict nonuniform four-step loops and exposed synchronization delays."""

import argparse
import json
import lzma
import re
from pathlib import Path
from statistics import mean

from . import execution
from . import resource_data as rd
from . import resource_probe as rp
from .clock_model import require

CUTS = (
    "2468",
    "8642",
    "4646",
    "6767",
    "6677",
    "8787",
    "9988",
    "2345",
    "4567",
    "6789",
    "2948",
    "5426",
)
PATHS = ("T", "B", "W" * 6, "G" * 6 + "F" + "W" * 6)
ARCHIVE = rd.ARCHIVE.with_name("cross_v1.json.xz")


def generate(cuts):
    require(re.fullmatch("[2-9]{4}", cuts), "unsupported four-slot split")
    steps = iter(map(int, cuts))

    def change(m):
        ops = (m[1] + m[3]).splitlines(True)
        k = next(steps)
        return "".join(ops[:k]) + m[2] + "".join(ops[k:])

    src, n = re.subn(
        r"((?:    v_wmma_[^\n]+\n){6})(    s_cbranch_scc1 \.Lsteady.*?\.Lcomp0\d+:\n)((?:    v_wmma_[^\n]+\n){3})",
        change,
        rp.cp.FIXTURE.read_text(),
        flags=re.S,
    )
    require(n == 4, "missing stages")
    return src


def core(src):
    stages = re.findall(r"((?:    v_wmma_[^\n]+\n)*)    s_cbranch_scc1 \.Lsteady\d+\n", src)
    cuts = "".join(str(s.count("v_wmma_")) for s in stages)
    require(src == generate(cuts), "unknown loop")
    return mean(execution.core(execution.schedule(int(k))) for k in cuts)


def mixed(path, k):
    require(path in PATHS and 1 <= k <= 9, "unknown path or cut")
    return "D" * 12 + "M" * k + path + "M" * (9 - k) + ("TB" if "W" in path else "")


def interpolate(train, path, k):
    anchors = (1, 3, 6, 9)
    lo = max(i for i in anchors if i <= k)
    hi = min(i for i in anchors if i >= k)
    a, b = [train[mixed(path, i)] for i in (lo, hi)]
    require(a["stable"] and b["stable"], "unstable anchor")
    if hi == lo:
        return a["sclk"]
    return a["sclk"] + (b["sclk"] - a["sclk"]) * (k - lo) / (hi - lo)


def configs():
    for cuts in CUTS:
        for n in (20, 36, 52):
            yield "light", cuts, n, rp.cp.instrument(generate(cuts), "light", n)
    for path in PATHS:
        for k in (2, 4, 5, 7, 8):
            name = mixed(path, k)
            for n in (16, 32, 48):
                yield name, 0, n, rp.micro(name, n)


def predict():
    train = rd.measure(rd.read())
    result = {"prefix" + k: core(generate(k)) for k in CUTS}
    for path in PATHS:
        for k in (2, 4, 5, 7, 8):
            result[mixed(path, k)] = interpolate(train, path, k)
    return result


def score(raw):
    pred = predict()
    require(
        pred == json.loads(ARCHIVE.with_name("cross_predictions.json").read_text()),
        "prediction drift",
    )
    got = rd.measure(raw, configs)
    require(got.keys() == pred.keys(), "missing samples")
    return {
        k: dict(**v, predicted=pred[k], error=abs(pred[k] / v["sclk"] - 1)) for k, v in got.items()
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--collect", type=Path)
    ap.add_argument("--archive", type=Path, default=ARCHIVE)
    a = ap.parse_args()
    if a.collect:
        raw = rd.collect(a.collect, configs)
        score(raw)
        with lzma.open(a.archive, "xb") as f:
            f.write(json.dumps(raw, separators=(",", ":")).encode())
    print(json.dumps(score(rd.read(a.archive)), sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
