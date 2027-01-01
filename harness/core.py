"""Trusted task plans and fail-closed evidence selection."""
from contextlib import contextmanager, nullcontext
import hashlib
import json
import re
import subprocess
import uuid
from pathlib import Path

from . import checkpoint, evidence, resources, sandbox, snapshot
from .checkpoint import interrupted
from .adapters import device, gfx1100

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


def verdict(project, row, current_tools=None):
    if row["status"] != "pass":
        return row["status"]
    try:
        meta = row["meta"]
        frozen = meta["snapshot"]
        if current_tools is not None and meta["tools"] != current_tools:
            return "unresolved"
        if (row["source"]["commit"] != frozen["revision"] or not meta["verified"]
                or frozen["revision"] != meta["scope"]["revision"]
                or (row["gate"] in project.GPU_GATES and "device.jsonl" not in row["sha256"])):
            return "unresolved"
        project.validate_output(row["gate"], Path(row["meta"]["output"]))
    except (KeyError, ValueError, OSError):
        return "unresolved"
    return "pass"


def status(home, root, key):
    plan = load(home, key)
    info = scope(root, plan)
    results = {name: "pending" for name in info["required"]}
    ids = {}
    current_tools = device.tools()
    for row in evidence.history(home, key):
        gate = row["gate"]
        if (row["meta"].get("scope") == info and gate in results
                and results[gate] != "fail"):
            ids[gate] = row["id"]
            results[gate] = verdict(PROJECTS[plan["project"]], row, current_tools)
    ok = bool(results) and not info["dirty"] and all(x == "pass" for x in results.values())
    from . import review
    reviewed = not info["changed"] or review.accepted(home, key, info, ids)
    ok = ok and reviewed
    return dict(**info, task=key, results=results, experiments=ids, review=reviewed, ready=ok)


def execute(home, root, key, gate, gpu=False, resume_id=None):
    plan = load(home, key)
    info = scope(root, plan)
    project = PROJECTS[plan["project"]]
    if home.resolve().is_relative_to(root.resolve()):
        raise ValueError("store evidence outside candidate")
    if info["dirty"] or gate not in info["required"]:
        raise ValueError("requires clean committed candidate and planned gate")
    if resume_id is not None and gate not in project.RESUMABLE:
        raise ValueError("gate does not support resume")
    is_gpu = gate in project.GPU_GATES
    if is_gpu and not gpu:
        raise ValueError("explicit --gpu required")
    token = uuid.uuid4().hex
    out = home / "artifacts" / token
    dest = home / "snapshots" / token
    out.mkdir(parents=True)
    meta = dict(scope=info, output=str(out), verified=False)
    requested = project.commands(dest, out)[gate]

    @contextmanager
    def managed(folder):
        kind = "gpu" if is_gpu else "cpu"
        with resources.lease(kind, plan["timeout"]) as reservation:
            meta["reservation"] = reservation
            meta["tools"] = device.tools()
            writable = device.binds(dest, gate)
            allowed = tuple(map(str, writable))
            frozen = snapshot.freeze(root, dest, info["revision"],
                                     submodules=is_gpu, writable=allowed)
            meta["snapshot"] = frozen
            command = sandbox.prepare(dest, out, requested, writable=writable,
                                      inputs=device.inputs(gate), gpu=is_gpu,
                                      **project.source_view(dest, gate))
            try:
                with device.observe(folder) if is_gpu else nullcontext():
                    with (checkpoint.watch(home, folder, key, gate, meta, project, dest, resume_id)
                          if gate in project.RESUMABLE else nullcontext()):
                        yield dest, command
            finally:
                snapshot.verify(dest, frozen, writable=allowed)
                if meta["tools"] != device.tools():
                    raise ValueError("toolchain changed during execution")
                if scope(root, load(home, key)) != info:
                    raise ValueError("task or candidate changed during execution")
                meta["verified"] = True

    row = evidence.run(home, root, key, gate, requested, plan["timeout"], meta, manage=managed)
    result = verdict(project, row)
    from . import learning
    learning.record(home, row, result, plan["project"])
    return dict(id=row["id"], gate=gate, status=result, duration=row["duration"],
                output=str(out), error=row.get("error") or (
                    "missing or invalid gate evidence" if result == "unresolved" else None))
