"""LLVM-only check of independent source fixtures. No project imports."""

import argparse
from pathlib import Path

from asm_opt.core import guard, new, require, save
from asm_opt.frontend import parse
from asm_opt.harness import build, check_binary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("sources", nargs="+", type=Path)
    args = ap.parse_args()
    out = new(args.out)
    summary = []
    with guard({s.parent for s in args.sources}):
        for path in args.sources:
            p = parse(path.read_bytes().decode())
            order = list(range(len(p.code)))
            base = build(out / path.stem / "baseline", p.source, path.stem, order)
            # Force expansion even when order is unchanged.
            expanded = p.render(order, {0: p.code[0].text})
            second = build(out / path.stem / "expanded", expanded, path.stem, order)
            check_binary(base, second, {})
            require(p.render(order) == p.source, "zero transform drift")
            summary.append(
                {
                    "source": str(path),
                    "instructions": len(order),
                    "original": base["co"],
                    "expanded": second["co"],
                    "metadata": base["metadata"],
                }
            )
            print(path.name, len(order), base["co"], flush=True)
    save(out / "zero.json", summary)


if __name__ == "__main__":
    main()
