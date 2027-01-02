"""Run with python3 -m harness from a trusted checkout."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from . import core, evidence, resources, snapshot


def cli():
    from . import secrets
    secrets.isolate()
    p = argparse.ArgumentParser()
    p.add_argument("--home", type=Path, default=os.getenv("HARNESS_HOME",
                   "~/.local/state/AmdKernelAutoGen/harness"))
    p.add_argument("--root", type=Path, default=Path.cwd())
    sub = p.add_subparsers(dest="action", required=True)
    from . import service
    service.arguments(sub)
    sub.add_parser("failures").add_argument("project", choices=core.PROJECTS)
    q = sub.add_parser("regress")
    q.add_argument("key")
    q.add_argument("--gpu", action="store_true")
    sub.add_parser("queue")
    r = sub.add_parser("review")
    r.add_argument("key")
    r.add_argument("config", type=Path)
    for command in ("freeze", "worktree", "inspect"):
        q = sub.add_parser(command)
        q.add_argument("name")
        if command != "inspect":
            q.add_argument("revision", default="HEAD", nargs="?")
    sub.add_parser("create").add_argument("file", type=Path)
    for action in ("status", "check", "run", "history", "verify", "reproduce"):
        q = sub.add_parser(action)
        q.add_argument("key")
        if action in ("run","reproduce"):
            q.add_argument("--gpu", action="store_true")
        if action == "run":
            q.add_argument("gate")
            q.add_argument("--resume-id")
    a = p.parse_args()
    home, root = a.home.expanduser().resolve(), a.root.resolve()
    if home.is_relative_to(root):
        raise ValueError("store evidence outside candidate")
    home.mkdir(mode=0o700, exist_ok=True, parents=True)
    from . import learning
    if a.action == "failures":
        return learning.failures(home, a.project)
    if a.action == "regress":
        return learning.replay(home, root, a.key, a.gpu)
    if a.action in ("serve", "submit", "job", "cancel", "apply"):
        return service.cli(a, home, root)
    if a.action == "review":
        from . import review
        if a.config.resolve().is_relative_to(root):
            raise ValueError("private config must be outside candidate")
        return review.inspect(home, root, a.key, json.loads(a.config.read_text()))
    if a.action == "queue":
        return resources.waiting()
    if a.action == "worktree":
        return {"path": str(snapshot.worktree(root, a.name, a.revision))}
    if a.action in ("freeze", "inspect"):
        folder = home / "frozen" / core.task_path(home, a.name).stem
        manifest = folder / "manifest.json"
        source = folder / "src"
        if a.action == "freeze":
            folder.mkdir(parents=True)
            data = snapshot.freeze(root, source, a.revision)
            with manifest.open("x") as stream:
                json.dump(data, stream, sort_keys=True)
        else:
            data = json.loads(manifest.read_text())
            snapshot.verify(source, data)
        return {"revision": data["revision"], "path": str(source), "digest": core.digest(data)}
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
        return core.execute(home, root, a.key, a.gate, a.gpu, resume_id=a.resume_id)
    report = core.status(home, root, a.key)
    if a.action == "check" and not report["ready"]:
        report["status"] = "blocked"
    return report


if __name__ == "__main__":
    try:
        result = cli()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if isinstance(result, dict) and result.get("status", "pass") not in {"pass", "pending", "running", "idle", "cancelled"}:
            sys.exit(1)
    except (RuntimeError, OSError, KeyError, TypeError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"harness: {exc}", file=sys.stderr)
        sys.exit(2)
