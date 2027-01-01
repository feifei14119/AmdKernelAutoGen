"""Run with python3 -m harness from a trusted checkout."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from . import core, evidence


def cli():
    p = argparse.ArgumentParser()
    p.add_argument("--home", type=Path, default=os.getenv("HARNESS_HOME",
                   "~/.local/state/AmdKernelAutoGen/harness"))
    p.add_argument("--root", type=Path, default=Path.cwd())
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("create").add_argument("file", type=Path)
    for action in ("status", "check", "run", "history", "verify", "reproduce"):
        q = sub.add_parser(action)
        q.add_argument("key")
        if action in ("run","reproduce"):
            q.add_argument("--gpu", action="store_true")
        if action == "run":
            q.add_argument("gate")
    a = p.parse_args()
    home, root = a.home.expanduser().resolve(), a.root.resolve()
    if home.is_relative_to(root):
        raise ValueError("store evidence outside candidate")
    home.mkdir(mode=0o700, exist_ok=True, parents=True)
    if a.action == "create":
        return core.create(home, root, json.loads(a.file.read_text()))
    if a.action == "history":
        return evidence.history(home, a.key)
    if a.action in ("verify", "reproduce"):
        row = evidence.verify(home, a.key)
        if a.action == "verify":
            return row
        if core.scope(root, core.load(home, row["task"])) != row["meta"]["scope"]:
            raise ValueError("missing original source or plan")
        return core.execute(home, root, row["task"], row["gate"], a.gpu)
    if a.action == "run":
        return core.execute(home, root, a.key, a.gate, a.gpu)
    report = core.status(home, root, a.key)
    if a.action == "check" and not report["ready"]:
        report["status"] = "blocked"
    return report


if __name__ == "__main__":
    try:
        result = cli()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if isinstance(result, dict) and result.get("status", "pass") != "pass":
            sys.exit(1)
    except (OSError, KeyError, TypeError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"harness: {exc}", file=sys.stderr)
        sys.exit(2)
