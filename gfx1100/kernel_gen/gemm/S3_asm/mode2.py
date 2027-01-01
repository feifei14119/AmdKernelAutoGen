"""Check a Mode 2 kernel or protect a draft without overwriting the input."""
import argparse
from pathlib import Path

from asm_opt.depctr import MODE2, protect, validate
from asm_opt.frontend import parse


def prepare(source, entry=None):
    if entry:
        # Only an explicit, unambiguous kernel symbol can opt a draft in.
        lines = source.splitlines(keepends=True)
        sites = [i for i, line in enumerate(lines) if line.strip() == entry + ":"]
        if len(sites) != 1 or "s_setreg" in source:
            raise ValueError("require one plain entry label and no existing register writes")
        lines.insert(sites[0] + 1, "    " + MODE2 + "\n")
        source = "".join(lines)
    return protect(source)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--protect", type=Path, help="write a new protected source")
    cli.add_argument("--entry", help="insert Mode 2 after this kernel label in an unmarked draft")
    args = cli.parse_args()
    if args.entry and not args.protect:
        cli.error("--entry requires --protect")
    try:
        source = args.source.read_text()
        if args.protect:
            source = prepare(source, args.entry)
        p = parse(source)
        validate(p, mandatory=True)
        if args.protect:
            with args.protect.open("x") as f:
                f.write(source)
        waits = [str(x.line) for x in p.code if x.op == "s_waitcnt_depctr"]
        print(f"Mode 2 CFG OK · {len(p.code)} instructions · {len(waits)} DEPCTR")
        print("source lines (expanded):", ", ".join(waits) or "none")
        print("Static VA_VDST check only. Still assemble and verify on GPU.")
    except (ValueError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
