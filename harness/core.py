"""Trusted task plans and fail-closed evidence selection."""
import hashlib
import json
import re
import subprocess
import uuid
from pathlib import Path

from . import evidence
from .adapters import gfx1100

PROJECTS = {"gfx1100": gfx1100}


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True).rstrip("\n")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def identity():
    base = Path(__file__).resolve().parent
    return digest({str(p.relative_to(base)): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in base.rglob("*.py")})


def task_path(home, key):
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", key):
        raise ValueError("invalid task name")
    return home / "tasks" / (key + ".json")


def create(home, root, spec):
    if not isinstance(spec, dict) or set(spec) - {
        "id", "project", "objective", "base", "requires", "timeout", "constraints"
    }:
        raise ValueError("unknown task fields")
    name = spec["id"]
    path = task_path(home, name)
    project = PROJECTS[spec["project"]]
    required = spec.get("requires", [])
    timeout = spec.get("timeout", 3600)
    if (not isinstance(spec["objective"], str) or not spec["objective"].strip()
            or not isinstance(required, list) or type(timeout) is not int or timeout <= 0
            or not set(required) <= project.commands(root, home).keys()):
        raise ValueError("invalid task plan")
    base = git(root, "rev-parse", "--verify", "--end-of-options", spec["base"] + "^{commit}")
    plan = dict(spec, base=base, timeout=timeout, requires=sorted(set(required)),
                trusted=identity(), schema=1)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as out:
        json.dump(plan, out, indent=2, ensure_ascii=False)
    return plan


def load(home, key):
    plan = json.loads(task_path(home, key).read_text())
    if plan["id"] != key or plan["trusted"] != identity():
        raise ValueError("trusted harness changed; use original checkout or a new task")
    return plan


def scope(root, plan):
    head = git(root, "rev-parse", "HEAD")
    paths = git(root, "diff", "--no-renames", "--name-only", "-z", plan["base"], "HEAD")
    changed = [p for p in paths.split("\0") if p]
    gates = set(plan["requires"]) | set(PROJECTS[plan["project"]].impact(changed))
    return dict(revision=head, changed=changed, required=sorted(gates),
                dirty=bool(git(root, "status", "--porcelain", "--untracked-files=normal")),
                plan=digest(plan))


def verdict(project, row):
    if row["status"] != "pass":
        return row["status"]
    try:
        project.validate_output(row["gate"], Path(row["meta"]["output"]))
    except (ValueError, OSError):
        return "unresolved"
    return "pass"


def status(home, root, key):
    plan = load(home, key)
    info = scope(root, plan)
    results = {name: "pending" for name in info["required"]}
    ids = {}
    for row in evidence.history(home, key):
        if row["meta"].get("scope") == info and row["gate"] in results:
            ids[row["gate"]] = row["id"]
            results[row["gate"]] = verdict(PROJECTS[plan["project"]], row)
    ok = bool(results) and not info["dirty"] and all(x == "pass" for x in results.values())
    return dict(**info, task=key, results=results, experiments=ids, ready=ok)


def execute(home, root, key, gate, gpu=False):
    plan = load(home, key)
    info = scope(root, plan)
    project = PROJECTS[plan["project"]]
    if info["dirty"] or gate not in info["required"]:
        raise ValueError("requires clean committed candidate and planned gate")
    if gate in project.GPU_GATES:
        raise ValueError("requires a managed GPU snapshot")
    out = home / "artifacts" / uuid.uuid4().hex
    out.mkdir(parents=True)
    row = evidence.run(home, root, key, gate, project.commands(root, out)[gate],
                       plan["timeout"], dict(scope=info, output=str(out)))
    return dict(id=row["id"], gate=gate, status=verdict(project, row),
                duration=row["duration"], output=str(out))
