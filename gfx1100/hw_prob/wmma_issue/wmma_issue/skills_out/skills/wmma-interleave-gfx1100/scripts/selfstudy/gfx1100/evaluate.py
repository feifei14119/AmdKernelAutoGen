"""Predicted vs measured issue cycles for every recorded case.

    python3 -m selfstudy.gfx1100.evaluate [fam ...] [--worst N] [--grep RE]
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict

from . import analyze as A
from . import model as M


def evaluate(fams=None, params=None, grep=None):
    data = {}
    for f in (fams or A.families()):
        for n, r in A.load(f).items():
            if r.get("error") or not r.get("rows"):
                continue
            if grep and not re.search(grep, n):
                continue
            data[(f, n)] = r
    per_fam = defaultdict(lambda: [0, 0, 0, 0, 0])   # cases, exact cases, rows, exact rows, abs
    cases = []
    for (f, n), r in data.items():
        try:
            s = M.score_case(r, params)
        except Exception as e:  # noqa: BLE001 - report and keep going
            s = {"n": sum(x.get("issue") is not None and x.get("role") in ("W", "item", "sentinel", "warm")
                          for x in r["rows"]),
                 "abs": float("inf"), "exact": 0, "first_bad": ("exception", str(e), "")}
        pf = per_fam[f]
        pf[0] += 1
        pf[1] += s["abs"] == 0
        pf[2] += s["n"]
        pf[3] += s["exact"]
        pf[4] += s["abs"]
        cases.append((s["abs"], n, f, s))
    return per_fam, sorted(cases, reverse=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("fams", nargs="*")
    ap.add_argument("--worst", type=int, default=25)
    ap.add_argument("--grep")
    ap.add_argument("--check", action="store_true", help="fail on incomplete scoring or row exact below 90%")
    a = ap.parse_args(argv)
    per_fam, cases = evaluate(a.fams or None, grep=a.grep)
    tot = [0] * 5
    print("%-10s %6s %8s %8s %8s %8s" % ("family", "cases", "exact%", "rows", "rowex%", "abs/row"))
    for f, v in sorted(per_fam.items()):
        tot = [x + y for x, y in zip(tot, v)]
        print("%-10s %6d %7.1f%% %8d %7.1f%% %8.2f" % (f, v[0], 100 * v[1] / max(v[0], 1), v[2],
                                                    100 * v[3] / max(v[2], 1), v[4] / max(v[2], 1)))
    print("%-10s %6d %7.1f%% %8d %7.1f%% %8.2f" % ("ALL", tot[0], 100 * tot[1] / max(tot[0], 1), tot[2],
                                                100 * tot[3] / max(tot[2], 1), tot[4] / max(tot[2], 1)))
    for e, n, f, s in cases[:a.worst]:
        if e:
            print("%5s %-8s %-44s %s" % (e, f, n, s["first_bad"]))

    errors = [(f, n) for f in (a.fams or A.families()) for n, r in A.load(f).items()
              if (not a.grep or re.search(a.grep, n)) and (r.get("error") or not r.get("rows"))]
    exceptions = [n for _, n, _, s in cases if s.get("first_bad") and s["first_bad"][0] == "exception"]
    if a.check and (not tot[2] or tot[3] / tot[2] < .90 or errors or exceptions):
        print("evaluation gate failed: capture errors={}, scoring exceptions={}".format(len(errors), len(exceptions)))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
