"""Durable local DAG queue. Start tick in a single-threaded Linux worker process."""
from contextlib import closing, contextmanager
import ctypes
from graphlib import TopologicalSorter
import json
import math
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time
import uuid

from . import core, evidence, snapshot

POLL = .1
DEFAULTS = dict(seconds=86400, max_attempts=2)


@contextmanager
def _db(home):
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(home / "jobs.sqlite3", timeout=30)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, state TEXT NOT NULL, updated REAL NOT NULL)""")
        db.execute("BEGIN IMMEDIATE")
        yield db


def _read(db, key):
    row = db.execute("SELECT state FROM jobs WHERE id=?", (key,)).fetchone()
    if not row:
        raise ValueError("unknown job")
    return json.loads(row[0])


def _save(db, state):
    db.execute("UPDATE jobs SET state=?,updated=? WHERE id=?",
               (json.dumps(state, allow_nan=False), time.time(), state["id"]))


def _positive(n):
    return type(n) in (int, float) and math.isfinite(n) and n > 0


def submit(home, spec):
    key = spec["id"]
    core.task_path(home, key)
    if not isinstance(spec["objective"], str) or not spec["objective"].strip():
        raise ValueError("missing objective")
    budget = DEFAULTS | spec.get("budget", {})
    for name, value in budget.items():
        if name in ("seconds", "gpu_seconds"):
            if not _positive(value):
                raise ValueError("invalid time budget")
        elif (name not in ("max_attempts", "max_tokens", "max_failures", "max_experiments")
              or type(value) is not int or value <= 0):
            raise ValueError("invalid budget")
    graph, steps = {}, []
    for step in spec["steps"]:
        name, role, deps = step["id"], step["role"], step.get("depends", [])
        core.task_path(home, name)
        if (name in graph or not isinstance(role, str) or not role.strip()
                or not isinstance(deps, list) or not all(isinstance(x, str) for x in deps)
                or len(set(deps)) != len(deps) or not _positive(step.get("timeout", budget["seconds"]))
                or type(step.get("gpu", False)) is not bool):
            raise ValueError("invalid step")
        graph[name] = deps
        steps.append(dict(id=name, role=role, status="pending", attempts=[]))
    if not graph or set(TopologicalSorter(graph).static_order()) != set(graph):
        raise ValueError("missing steps or dependencies")
    state = dict(id=key, spec=spec, budget=budget, status="pending", steps=steps,
                 used=dict(seconds=0, gpu_seconds=0, tokens=0, failures=0, experiments=0),
                 created=time.time())
    with _db(home) as db:
        try:
            db.execute("INSERT INTO jobs VALUES (?, ?, ?)",
                       (key, json.dumps(state, allow_nan=False), state["created"]))
        except sqlite3.IntegrityError:
            raise ValueError("duplicate job") from None
    return dict(id=key, status="pending")


def _identity(pid):
    # PID plus kernel start ticks protects against reuse. Zombies hold no work.
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        if fields[0] != "Z":
            return [pid, fields[19], Path("/proc/sys/kernel/random/boot_id").read_text().strip()]
    except (FileNotFoundError, ProcessLookupError):
        pass
    return None


def _alive(identity):
    return bool(identity and _identity(identity[0]) == identity)


def _receipt(folder, interrupted=False):
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("missing attempt")
    files = {}
    for p in folder.iterdir():
        if p.is_symlink():
            raise ValueError("linked attempt artifact")
        if p.name == "source":
            manifest = folder / "source.json"
            if interrupted and not manifest.exists():
                # An interrupted clone is evidence only. Never reuse that tree.
                files[p.name] = {str(item.relative_to(p)): (
                    ["link", os.readlink(item)] if item.is_symlink() else ["file", evidence._digest(item)])
                    for item in p.rglob("*") if item.is_symlink() or not item.is_dir()}
            else:
                snapshot.verify(p, json.loads(manifest.read_text()))
        else:
            files[p.name] = evidence.inventory(p) if p.is_dir() else evidence._digest(p)
    if (folder / "source.json").exists() and not (folder / "source").exists():
        raise ValueError("missing job snapshot")
    return core.digest(files)


def _check(home, state):
    for step in state["steps"]:
        for attempt in step["attempts"]:
            if "result" not in attempt:
                continue
            if attempt.get("receipt") != _receipt(Path(attempt["folder"]),
                                                  attempt["result"]["status"] != "pass"):
                raise ValueError("job evidence changed")
            result = attempt["result"]
            if step["role"] == "gate" and result["status"] == "pass":
                row = evidence.verify(home, result["id"])
                if row["status"] != "pass" or row["source"]["commit"] != state["spec"]["revision"]:
                    raise ValueError("invalid gate receipt")


def _validate(home, state):
    try:
        _check(home, state)
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as error:
        state.update(status="unresolved", error=f"evidence: {error}")


def status(home, id):
    with _db(home) as db:
        state = _read(db, id)
    _validate(home, state)
    return state


def cancel(home, id):
    with _db(home) as db:
        state = _read(db, id)
        if state["status"] == "running":
            state["cancel_requested"] = True
        elif state["status"] == "pending":
            state["status"] = "cancelled"
        _save(db, state)
    return dict(id=id, status=state["status"])


def _limit(state, step):
    b, used = state["budget"], state["used"]
    limits = [b["seconds"] - used["seconds"], step.get("timeout", b["seconds"])]
    if step.get("gpu") and "gpu_seconds" in b:
        limits.append(b["gpu_seconds"] - used["gpu_seconds"])
    for key in ("tokens", "failures", "experiments"):
        if "max_" + key in b and used[key] >= b["max_" + key]:
            return 0
    return min(limits)


def _complete(state, result, elapsed):
    active = state.pop("active")
    idx = active["index"]
    row = state["steps"][idx]
    attempt = row["attempts"][-1]
    used, budget = state["used"], state["budget"]
    used["seconds"] += elapsed
    if state["spec"]["steps"][idx].get("gpu"):
        used["gpu_seconds"] += elapsed
    try:
        attempt["receipt"] = _receipt(Path(attempt["folder"]), result["status"] != "pass")
    except Exception as error:
        result = dict(status="unresolved", error=f"invalid artifacts: {error}")
    tokens = result.get("tokens", 0)
    if type(tokens) is not int or tokens < 0:
        result = dict(status="unresolved", error="invalid token accounting")
    else:
        used["tokens"] += tokens
    outcome = result["status"]
    if state.get("cancel_requested"):
        outcome = "cancelled"
    elif ("max_tokens" in budget and ("tokens" not in result or used["tokens"] > budget["max_tokens"])):
        outcome = "unresolved"
        state["error"] = "token budget exceeded or unknown"
    elif outcome == "retry":
        outcome = "pending" if len(row["attempts"]) < budget["max_attempts"] else "unresolved"
    if outcome not in ("pass", "cancelled"):
        used["failures"] += 1
    attempt.update(result=result, elapsed=elapsed, finished=time.time(), status=outcome)
    row["status"] = outcome
    state["status"] = ("pending" if outcome == "pass" and any(
        s["status"] != "pass" for s in state["steps"]) else outcome)
    return dict(id=state["id"], step=row["id"], status="retry" if outcome == "pending" else outcome,
                job_status=state["status"])


def _claim(home):
    with _db(home) as db:
        entries = db.execute("SELECT state FROM jobs ORDER BY updated").fetchall()
        for (raw,) in entries:
            state = json.loads(raw)
            if state["status"] == "running":
                active = state["active"]
                if _alive(active["owner"]) or _alive(active.get("guard")):
                    continue
                # A missing final receipt is never treated as success. Charge
                # elapsed time conservatively, including any unobserved gap.
                elapsed = max(0, min(active["timeout"], time.time() - active["start"]))
                _complete(state, dict(status="retry", error="worker lost"), elapsed)
                _save(db, state)
            if state["status"] != "pending":
                continue
            _validate(home, state)
            if state["status"] != "pending":
                _save(db, state)
                continue
            done = {row["id"] for row in state["steps"] if row["status"] == "pass"}
            for idx, step in enumerate(state["spec"]["steps"]):
                if step["id"] in done or not done.issuperset(step.get("depends", [])):
                    continue
                timeout = _limit(state, step)
                if timeout <= 0:
                    state.update(status="unresolved", error="budget exhausted")
                    _save(db, state)
                    break
                folder = home.resolve() / "jobs" / state["id"] / step["id"] / uuid.uuid4().hex
                folder.mkdir(parents=True, mode=0o700)
                now = time.time()
                state.update(status="running", active=dict(index=idx, owner=_identity(os.getpid()),
                             start=now, heartbeat=now, timeout=timeout, folder=str(folder)))
                row = state["steps"][idx]
                row["status"] = "running"
                row["attempts"].append(dict(folder=str(folder), started=now, timeout=timeout))
                state["used"]["experiments"] += 1
                _save(db, state)
                return state


def _runner(runner, job, step, folder, timeout):
    try:
        result = runner(job, step, folder, timeout)
        if not isinstance(result, dict) or result.get("status") not in ("pass", "fail", "unresolved", "retry"):
            raise ValueError("invalid runner result")
        data = json.dumps(result, allow_nan=False)
    except BaseException as error:
        data = json.dumps(dict(status="unresolved", error=type(error).__name__))
    (folder / "runner.json").write_text(data)


def _drain():
    # As a Linux child subreaper we adopt even descendants that called setsid.
    path = Path(f"/proc/self/task/{os.getpid()}/children")
    while True:
        children = path.read_text().split()
        if not children:
            return
        for pid in map(int, children):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        try:
            os.waitpid(-1, 0)
        except ChildProcessError:
            return


def _guard(home, state, runner, parent):
    active = state["active"]
    folder = Path(active["folder"])
    if ctypes.CDLL(None).prctl(36, 1, 0, 0, 0):  # PR_SET_CHILD_SUBREAPER
        raise OSError("cannot supervise descendants")
    os.setsid()
    pid = os.fork()
    if not pid:
        try:
            _runner(runner, state["spec"], state["spec"]["steps"][active["index"]],
                    folder, active["timeout"])
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(0)
        finally:
            os._exit(1)
    deadline = time.monotonic() + active["timeout"]
    try:
        while True:
            child, code = os.waitpid(pid, os.WNOHANG)
            if child:
                if code != 0:
                    return dict(status="retry", error=f"runner exited {os.waitstatus_to_exitcode(code)}")
                return json.loads((folder / "runner.json").read_text())
            if os.getppid() != parent:
                return dict(status="retry", error="owner lost")
            if time.monotonic() >= deadline:
                return dict(status="unresolved", error="timeout")
            with _db(home) as db:
                current = _read(db, state["id"])
                if current.get("cancel_requested"):
                    return dict(status="unresolved", error="cancelled")
                current["active"]["heartbeat"] = time.time()
                _save(db, current)
            time.sleep(max(0, min(POLL, deadline - time.monotonic())))
    finally:
        _drain()


def tick(home, runner):
    state = _claim(home)
    if not state:
        return dict(status="idle")
    active = state["active"]
    folder = Path(active["folder"])
    start = time.monotonic()
    parent = os.getpid()
    sys.stdout.flush()
    sys.stderr.flush()
    rd, wr = os.pipe()
    pid = os.fork()
    if not pid:
        try:
            os.close(wr)
            if os.read(rd, 1) != b"1":
                os._exit(1)
            os.close(rd)
            result = _guard(home, state, runner, parent)
            (folder / "result.json").write_text(json.dumps(result, allow_nan=False))
            os._exit(0)
        finally:
            os._exit(1)
    os.close(rd)
    try:
        with _db(home) as db:
            current = _read(db, state["id"])
            current["active"]["guard"] = _identity(pid)
            _save(db, current)
        os.write(wr, b"1")
    finally:
        os.close(wr)
    _, code = os.waitpid(pid, 0)
    result = (json.loads((folder / "result.json").read_text()) if code == 0 else
              dict(status="unresolved", error="supervisor failure"))
    with _db(home) as db:
        current = _read(db, state["id"])
        response = _complete(current, result, time.monotonic() - start)
        _save(db, current)
    return response
