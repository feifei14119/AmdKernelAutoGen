"""Control pre-window instruction padding for all cut positions in the four sync paths."""

import argparse
import json
import lzma
from pathlib import Path
from statistics import median

from . import cross
from . import resource_data as rd
from . import resource_probe as rp
from .clock_model import require

ARCHIVE = rd.ARCHIVE.with_name("phase_v1.json.xz")


def configs():
    for path in cross.PATHS:
        for k in range(1, 10):
            seq = cross.mixed(path, k)
            for pad in (0, 1, 2, 3):
                for n in (16, 48):
                    text = rp.micro(seq, n)
                    marker = "    s_mov_b32 s44, "
                    require(text.count(marker) == 1, "counter marker")
                    yield seq, pad, n, text.replace(marker, "    s_nop 0\n" * pad + marker)


def score(raw):
    from hashlib import sha256

    train = rd.measure(rd.read())
    held = cross.score(rd.read(cross.ARCHIVE))
    result = {}
    for seq, pad, n, text in configs():
        r = raw["cases"][f"{seq}-{pad}-{n}"]
        require(
            r["source"] == sha256(text.encode()).hexdigest() and len(r["plain"]) == 10,
            "source or batches",
        )
        if n == 16:
            ref = (train if seq in train else held)[seq]
            if pad == 0:
                result[seq] = dict(reference=ref["sclk"], slopes=[], drift=0)
            lo = r
        else:
            row = result[seq]
            values = [
                (median(b["cycles"]) - median(a["cycles"])) / 32
                for a, b in zip(lo["plain"][3:], r["plain"][3:])
            ]
            center = median(values)
            row["slopes"].append(center)
            row["drift"] = max(row["drift"], max(abs(x / center - 1) for x in values))
            if pad == 3:
                row["max_error"] = max(abs(x / row["reference"] - 1) for x in row["slopes"])
                row["stable"] = (
                    max(row["max_error"], row["drift"]) <= 0.02
                    and (train if seq in train else held)[seq]["stable"]
                )
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", type=Path)
    ap.add_argument("--archive", type=Path, default=ARCHIVE)
    a = ap.parse_args()
    if a.collect:
        raw = rd.collect(a.collect, configs)
        score(raw)
        with lzma.open(a.archive, "xb") as f:
            f.write(json.dumps(raw, separators=(",", ":")).encode())
    print(json.dumps(score(rd.read(a.archive)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
