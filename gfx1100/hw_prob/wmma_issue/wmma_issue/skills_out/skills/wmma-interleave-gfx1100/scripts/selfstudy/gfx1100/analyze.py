"""Read raw timelines and extract per-case facts.

    python3 -m selfstudy.gfx1100.analyze                    # families and case counts
    python3 -m selfstudy.gfx1100.analyze FAMILY [GLOB]      # cases: steady WMMA gap / stream span
    python3 -m selfstudy.gfx1100.analyze FAMILY CASE --rows # one case: every traced line

steady(case)  -> {"gap": W(g+1)-W(g), "c": [(cls, c or None)], "gaps": all W gaps}
               for the steady measured group g = 1 (group 0 follows the warmup,
               the last group precedes the sentinel; all are kept in "gaps").
stream_issue(case) -> issue cycles of the items relative to the first item.
"""
from __future__ import annotations

import fnmatch
import statistics
import sys
from typing import Dict, List

from . import paths

RAW = paths.RAW


def families() -> List[str]:
    return paths.raw_families()


def load(fam: str) -> Dict[str, dict]:
    """Single-wave cases of a family (the model is single-wave; multi-wave cases are read by their tests)."""
    return {n: r for n, r in paths.load_raw(fam).items() if r.get("threads", 32) <= 32}


def load_all() -> Dict[str, dict]:
    out = {}
    for fam in families():
        out.update(load(fam))
    return out


def group_rows(r: dict, g: int) -> List[dict]:
    return [x for x in r["rows"] if x["role"] == "item" and x["group"] == g]


def steady(r: dict, g: int = 1) -> dict:
    gaps = r.get("w_gaps") or []
    rows = group_rows(r, g)
    return {"gap": gaps[g] if len(gaps) > g else None, "gaps": gaps,
            "c": [(x["cls"], x["c"]) for x in rows], "stall": [x["stall"] for x in rows]}


def stream_issue(r: dict) -> List:
    rows = [x for x in r["rows"] if x["role"] in ("item", "fence")]
    base = next((x["issue"] for x in rows if x["issue"] is not None), 0)
    return [(x["cls"] or x["text"], None if x["issue"] is None else x["issue"] - base) for x in rows]


def deltas(xs: List) -> List:
    v = [x for _c, x in xs if x is not None]
    return [b - a for a, b in zip(v, v[1:])]


def median(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if "-h" in argv or "--help" in argv:
        print(__doc__)
        return 0
    rows = "--rows" in argv
    args = [x for x in argv if x != "--rows"]
    if not args:
        for fam in families():
            d = paths.load_raw(fam)
            print("{:12s} {:6d} cases  {:4d} errors".format(fam, len(d), sum(bool(r.get("error")) for r in d.values())))
        return 0
    d = paths.load_raw(args[0])
    if not d:
        raise SystemExit("no raw data for family {!r} (families: {})".format(args[0], " ".join(families())))
    names = sorted(fnmatch.filter(d, args[1])) if len(args) > 1 else sorted(d)
    for n in names:
        r = d[n]
        if r.get("error"):
            print("{}  error: {}".format(n, r["error"]))
        elif rows:
            print(n)
            for x in r["rows"]:
                print("  {:>6} {:>4} {:5s} g{:<2} {}".format("-" if x["issue"] is None else x["issue"],
                                                        "" if x["stall"] is None else x["stall"],
                                                        x["role"], x["group"], x["text"]))
        elif r.get("stream"):
            print("{}  stream {}".format(n, " ".join("{}@{}".format(c, t) for c, t in stream_issue(r))))
        else:
            st = steady(r)
            print("{}  gap {}  gaps {}  group1 {}".format(n, st["gap"], st["gaps"],
                                                          " ".join("{}@{}".format(c, t) for c, t in st["c"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
