"""Post-freeze comparison of measured descendants. Never imported by search.

Run as python -m asm_opt.test.lineage_audit OLD/search NEW/search SYMBOL.
A missing measured child is not proof of lost legality. An absent parent
may be a synthetic projection or a same-round intermediate.
"""
import argparse
import json
from collections import Counter
from pathlib import Path

from asm_opt.core import read, require, sha


def inspect(root, symbol):
    checkpoint = read(root / "checkpoint.json")
    require("summary.json" in checkpoint["steps"] or (root/"summary.json").is_file(),
            "unfinished run")
    rows, rounds, base = {}, [], None
    for key, value in sorted(checkpoint["steps"].items()):
        if not key.startswith("round-"):
            continue
        require(Path(key).name == key and sha(root/key) == value, "round evidence drift")
        rec = read(root/key)
        if rec["symbol"] != symbol:
            continue
        require(rec["round"] == len(rounds), "missing round")
        current = rec["base"]
        base = base or current
        require(current["source_sha256"] == base["source_sha256"], "baseline changed")
        rounds.append(len(rec["rows"]))
        for x in rec["rows"]:
            require(x["id"] not in rows and x["symbol"] == symbol, "duplicate or foreign trial")
            rows[x["id"]] = x
    require(base and rows, "no measurements")
    return base, rows, rounds


def ancestry(base, rows, key):
    seen = set()
    while key in rows:
        require(key not in seen, "parent cycle")
        seen.add(key)
        yield rows[key]
        key = rows[key]["parent"]
    if key != base["id"]:
        yield None


def compare(a, b):
    require(a[0]["source_sha256"] == b[0]["source_sha256"], "unmatched ISA")
    def describe(data):
        base, rows, rounds = data
        chain = Counter()
        unresolved = 0
        pairs = set()
        for key, row in rows.items():
            path = list(ancestry(base, rows, key))
            if path[-1] is None:
                unresolved += 1
            else:
                chain[len(path)] += 1
            parent = rows.get(row["parent"], base if row["parent"] == base["id"] else None)
            if parent:
                pairs.add((parent["plain_sha256"], row["plain_sha256"]))
        return dict(rounds=rounds, measured=len(rows), linked_depth=dict(chain),
                    unresolved_ancestry=unresolved, origins=dict(Counter(r["origin"] for r in rows.values()))), pairs
    old, left = describe(a)
    new, right = describe(b)
    return dict(source=a[0]["source_sha256"], before=old, after=new,
                common_binary_transitions=len(left & right),
                only_before=len(left-right), only_after=len(right-left))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    p.add_argument("symbol")
    args = p.parse_args()
    print(json.dumps(compare(inspect(args.before, args.symbol),
                             inspect(args.after, args.symbol)), indent=2))
