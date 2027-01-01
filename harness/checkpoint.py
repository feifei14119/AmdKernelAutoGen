"""Trusted case seals live outside both the candidate snapshot and its output mount."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import shutil
import threading
import time

from . import evidence, snapshot


def _read(path):
    return json.loads(path.read_text())


def _save(path, record):
    temp = path.with_suffix(".pending")
    with temp.open("x") as stream:
        json.dump(record, stream, sort_keys=True, allow_nan=False)
    temp.rename(path)


def interrupted(home, key, info, gate):
    latest = None
    for path in (home / "checkpoints").glob("*/manifest.json"):
        row = _read(path)
        if row["task"] == key and row["scope"] == info and row["gate"] == gate:
            if latest is None or row["started"] > latest[0]:
                latest = row["started"], path.parent.name
    if latest:
        run = latest[1]
        if not (home / "runs" / run / "record.json").exists():
            return run
        if evidence.verify(home, run).get("error") == "timeout":
            return run
    return None


def _restore(home, previous, manifest, out, cases):
    if not re.fullmatch("[0-9a-f]{32}", previous):
        raise ValueError("invalid checkpoint ID")
    old = home / "checkpoints" / previous
    before = _read(old / "manifest.json")
    if any(before[k] != manifest[k] for k in ("task", "scope", "gate", "tools", "source", "plans")):
        raise ValueError("checkpoint identity mismatch")
    if interrupted(home, before["task"], before["scope"], before["gate"]) != previous:
        raise ValueError("only the latest interrupted run is resumable")
    telemetry = home / "runs" / previous / "device.jsonl"
    rows = list(map(json.loads, telemetry.read_text().splitlines()))
    if not rows or rows[0]["phase"] != "identity" or any(r["phase"] == "error" for r in rows):
        raise ValueError("untrusted prior measurement conditions")
    frozen = before["snapshot"]
    snapshot.verify(Path(before["dest"]), frozen, writable=frozen["writable"])
    origin = Path(before["output"])
    if origin.is_symlink() or origin.parent != home / "artifacts":
        raise ValueError("invalid checkpoint source")
    missing = False
    for name in cases:
        folder = origin / name
        seal = old / (name + ".json")
        if not seal.exists():
            missing = True
            # Compilation may be restarted. Once timing started, never silently
            # replace a failed, interrupted or unsealed measurement.
            if folder.is_symlink() or (folder / "search.log").exists() or (folder / "complete.json").exists():
                raise ValueError(f"unsealed timing requires independent review: {name}")
            continue
        if missing or _read(seal) != evidence.inventory(folder):
            raise ValueError("noncontiguous or modified checkpoint")
        shutil.copytree(folder, out / name, symlinks=True)
        if evidence.inventory(out / name) != _read(seal):
            raise ValueError("changed checkpoint while copying")
    return rows[0]


@contextmanager
def watch(home, folder, key, gate, meta, project, dest, previous):
    out = Path(meta["output"])
    plans = project.prepare_cases(gate, out)
    journal = home / "checkpoints" / folder.name
    manifest = dict(task=key, gate=gate, scope=meta["scope"], tools=meta["tools"],
                    output=str(out), dest=str(dest), snapshot=meta["snapshot"],
                    source=meta["snapshot"]["source_sha256"], plans=plans, started=time.time_ns())
    if previous:
        identity = _restore(home, previous, manifest, out, plans)
        current = json.loads((folder / "device.jsonl").read_text().splitlines()[0])
        if any(identity[k] != current[k] for k in identity if k != "ns"):
            raise ValueError("device changed across checkpoint")
    journal.mkdir(parents=True)
    _save(journal / "manifest.json", manifest)
    meta["checkpoint"] = folder.name
    meta["resumed_from"] = previous
    stop = threading.Event()
    errors = []
    sealed = {}

    def seal():
        for name, plan in plans.items():
            if name in sealed:
                continue
            case = out / name
            if not (case / "complete.json").is_file():
                break
            files = evidence.inventory(case)
            project.check_case(gate, case, plan)
            _save(journal / (name + ".json"), files)
            sealed[name] = files

    def poll():
        while not stop.wait(.25):
            try:
                seal()
            except Exception as exc:
                errors.append(str(exc))
                return

    seal()
    thread = threading.Thread(target=poll, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
        if errors:
            raise ValueError(errors[0])
        seal()
        for name, files in sealed.items():
            if evidence.inventory(out / name) != files:
                raise ValueError(f"case changed after seal: {name}")
        meta["sealed"] = list(sealed)
