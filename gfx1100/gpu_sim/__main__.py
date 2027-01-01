"""CLI for gfx1100 experiments. Relative assembly paths resolve beside the JSON input."""

import argparse
import json
import lzma
import subprocess
import sys
from pathlib import Path

from .api import analyze, batch, requests
from .capture import measure
from .profile import DEFAULT, RECORD, check, compile_profile, load, read, save
from .validation import ARCHIVE, pack, replay, validate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, default=DEFAULT)
    commands = parser.add_subparsers(dest="cmd", required=True)
    for k in ["run", "batch", "requests", "calibrate", "validate", "replay", "measure"]:
        sub = commands.add_parser(k)
        sub.add_argument("-o", "--output", type=Path, required=k in ("measure", "calibrate"))
        if k in ("run", "batch"):
            sub.add_argument("input", type=Path)
        if k == "run":
            sub.add_argument("--html", type=Path)
            sub.add_argument("--detail", action="store_true")
        if k == "measure":
            sub.add_argument("--gpu", action="store_true", required=True)
        if k == "requests":
            sub.add_argument(
                "--inspect", type=Path, help="diagnose an incomplete device JSON without running it"
            )
        if k == "calibrate":
            sub.add_argument("--snapshot", type=Path, default=RECORD)
        if k in ("validate", "replay"):
            sub.add_argument("--archive", type=Path, default=ARCHIVE)
        if k == "validate":
            sub.add_argument("--check", action="store_true")
    a = parser.parse_args()
    try:
        targets = [f.resolve() for f in [a.output, getattr(a, "html", None)] if f]
        check(
            len(set(targets)) == len(targets) and not any(f.exists() for f in targets),
            "use distinct new output paths",
        )
        if a.cmd == "requests" and a.inspect:
            data = read(a.inspect)
            r = requests(data.get("device", data))
        elif a.cmd == "calibrate":
            r = compile_profile(read(a.snapshot))
        else:
            p = load(a.profile)
            if a.cmd == "measure":
                root = measure(p, gpu=a.gpu)
                pack(root, a.output)
                print(root)
                return 0
            if a.cmd == "validate":
                r = validate(p, a.archive)
            if a.cmd == "replay":
                r = replay(p, a.archive)
            if a.cmd == "requests":
                r = requests(p)
            if a.cmd == "batch":
                r = batch(read(a.input), p, base=a.input.parent)
            if a.cmd == "run":
                spec = {"file": a.input.name} if a.input.suffix == ".s" else read(a.input)
                r = analyze(spec, p, base=a.input.parent, detail=bool(a.html or a.detail))
                if a.html:
                    from .web import render

                    text = render(r)
                    with a.html.open("x") as f:
                        f.write(text)
                    if not (a.detail or spec.get("detail")):
                        r.pop("events")
        if a.output:
            save(a.output, r)
        if not a.output or a.cmd == "validate":
            print(
                json.dumps(
                    r["gates"] if a.output else r, ensure_ascii=False, indent=2, allow_nan=False
                )
            )
        return int(a.cmd == "validate" and a.check and not r["passed"])
    except (
        ValueError,
        TypeError,
        KeyError,
        OSError,
        subprocess.CalledProcessError,
        lzma.LZMAError,
        EOFError,
        AttributeError,
    ) as exc:
        print(
            json.dumps(dict(status="unsupported", reason=str(exc)), ensure_ascii=False),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
