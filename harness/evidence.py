"""Local experiment ledger. Keep home outside the candidate's write boundary."""
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import uuid


def _digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or invalid evidence: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@contextmanager
def _index(home):
    home.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(home / "evidence.sqlite3", timeout=30)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY, task TEXT NOT NULL, digest TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS by_task ON runs(task)")
        yield db


def _source(root):
    def git(*args):
        try:
            return subprocess.check_output(
                ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args], cwd=root, stderr=subprocess.DEVNULL, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None

    head = git("rev-parse", "--verify", "HEAD")
    if not head:
        return {"commit": None}
    commit = head.decode("ascii").strip()
    diff = git("diff", "--no-ext-diff", "--no-textconv", "--binary", commit, "--")
    files = git("ls-files", "--others", "--exclude-standard", "-z")
    return {"commit": commit,
            "tracked_patch_sha256": hashlib.sha256(diff).hexdigest() if diff is not None else None,
            "untracked_count": files.count(b"\0") if files is not None else None}


def run(home: Path, root: Path, task: str, gate: str, argv: list[str],
        timeout: float, meta: dict, *, manage=None) -> dict:
    """Capture binary output directly to disk. Status describes process execution."""
    root = root.resolve()
    key = uuid.uuid4().hex
    folder = home / "runs" / key
    record = dict(id=key, task=task, gate=gate, meta=meta, cwd=str(root),
                  argv=argv, command=shlex.join(argv), timeout=timeout,
                  source=_source(root), environment={
                      "platform": platform.platform(), "machine": platform.machine(),
                      "host": platform.node(), "python": sys.version,
                      "executable": shutil.which(argv[0]),
                      "variables": {k: os.environ[k] for k in
                                    ("PATH", "LANG", "LC_ALL", "TZ", "OMP_NUM_THREADS")
                                    if k in os.environ}})
    json.dumps(record, allow_nan=False)
    folder.mkdir(mode=0o700, parents=True)
    logs = ("stdout.log", "stderr.log")
    with (folder / logs[0]).open("xb") as out, (folder / logs[1]).open("xb") as err:
        record.update(started=datetime.now(timezone.utc).isoformat(),
                      code=None, status="unresolved")
        start = time.monotonic()
        try:
            with (manage(folder) if manage else nullcontext((root, argv))) as (cwd, command):
                if manage:
                    record.update(cwd=str(cwd), argv=command, command=shlex.join(command),
                                  source=_source(cwd))
                    record["environment"]["executable"] = shutil.which(command[0])
                proc = subprocess.Popen(command, cwd=cwd, start_new_session=True,
                                        stdin=subprocess.DEVNULL, stdout=out, stderr=err)
                try:
                    code = proc.wait(timeout=timeout)
                    record.update(code=code, status="pass" if code == 0 else "fail")
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    record.update(code=proc.wait(), error="timeout")
                except BaseException:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.wait()
                    raise
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            record.update(status="unresolved", error=str(exc))
        record["duration"] = time.monotonic() - start
    if "output" in meta:
        try:
            record["outputs"] = inventory(Path(meta["output"]))
        except (OSError, ValueError) as exc:
            record.update(status="unresolved", error=str(exc))
    if (folder / "device.jsonl").exists():
        logs += ("device.jsonl",)
    record["sha256"] = {name: _digest(folder / name) for name in logs}
    path = folder / "record.json"
    data = json.dumps(record, sort_keys=True, allow_nan=False, indent=2).encode()
    path.write_bytes(data)
    with _index(home) as db:
        db.execute("INSERT INTO runs VALUES (?, ?, ?)",
                   (key, task, hashlib.sha256(data).hexdigest()))
    return json.loads(data)


def verify(home: Path, id: str) -> dict:
    try:
        with _index(home) as db:
            row = db.execute("SELECT task, digest FROM runs WHERE id=?", (id,)).fetchone()
    except (OSError, sqlite3.Error) as exc:
        raise ValueError("unreadable evidence index") from exc
    if not row or uuid.UUID(id).hex != id:
        raise ValueError(f"unknown experiment: {id}")
    folder = home / "runs" / id
    path = folder / "record.json"
    try:
        if folder.is_symlink() or path.is_symlink() or not path.is_file():
            raise ValueError(f"invalid record: {id}")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != row[1]:
            raise ValueError(f"record modified: {id}")
        record = json.loads(data)
        if record["task"] != row[0] or record["id"] != id:
            raise ValueError(f"index mismatch: {id}")
        for name in record["sha256"]:
            if _digest(folder / name) != record["sha256"][name]:
                raise ValueError(f"log modified: {id}/{name}")
        if "outputs" in record and inventory(Path(record["meta"]["output"])) != record["outputs"]:
            raise ValueError(f"changed experiment artifacts: {id}")
        return record
    except (OSError, KeyError) as exc:
        raise ValueError(f"invalid evidence: {id}") from exc


def history(home: Path, task: str) -> list[dict]:
    """Return verified experiments in insertion order, including failures."""
    with _index(home) as db:
        keys = db.execute("SELECT id FROM runs WHERE task=? ORDER BY rowid", (task,)).fetchall()
    return [verify(home, key) for key, in keys]


def inventory(folder):
    """Content receipts for external outputs, including raw failed panels."""
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("invalid output directory")
    files = {}
    for path in folder.rglob("*"):
        if path.is_symlink():
            raise ValueError("linked output")
        if not path.is_dir():
            files[str(path.relative_to(folder))] = _digest(path)
    return files
