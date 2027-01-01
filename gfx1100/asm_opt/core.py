"""Versioned, content-addressed records. No ROCm or operator imports."""

import hashlib
import json
import re
import os
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Protocol

API = 1
ROOT = Path(__file__).resolve().parent


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        default=lambda o: asdict(o) if is_dataclass(o) else list(o),
    )


def digest(value):
    data = value if isinstance(value, bytes) else canonical(value).encode()
    return hashlib.sha256(data).hexdigest()


def sha(path):
    return digest(Path(path).read_bytes())


def read(path):
    def fail(token):
        raise ValueError(f"non-finite value: {token}")

    return json.loads(Path(path).read_text(), parse_constant=fail)


def save(path, data):
    path = Path(path)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        f.write(canonical(data) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def event(root, stage, **fields):
    log = safe(root / "ledger.jsonl")
    require(not log.exists() or log.stat().st_nlink == 1, "refuse shared ledger")
    with log.open("a") as f:
        f.write(canonical(dict(stage=stage, time_ns=time.time_ns(), **fields)) + "\n")
        f.flush()
        os.fsync(f.fileno())


def safe(path):
    p = Path(path).absolute()
    require(not any(x.is_symlink() for x in [p, *p.parents]), "symlink in output path")
    require(not {re.sub(r"^S[0-9]+_", "", part) for part in p.parts} & {"..", "hip", "design", "hw_prob"}, "protected path")
    # The assembler may publish below these two namespaces. Never allow
    # writes to the reference sources, host, reports or templates.
    for i, part in enumerate(p.parts):
        if re.fullmatch(r"(?:S[0-9]+_)?asm", part):
            require(
                i + 2 < len(p.parts) and p.parts[i + 1] in {"runs", "selected"},
                "protected path",
            )
    return p.resolve()


def new(path):
    p = safe(path)
    p.mkdir(parents=True, exist_ok=False)
    return p


def snapshot(path):
    p = Path(path)
    if p.is_file():
        return sha(p)
    require(p.is_dir(), f"missing input {p}")
    return digest(
        [
            (
                str(f.relative_to(p)),
                os.readlink(f) if f.is_symlink() else sha(f) if f.is_file() else None,
            )
            for f in sorted(p.rglob("*"))
        ]
    )


@contextmanager
def guard(paths):
    before = {str(p): snapshot(p) for p in paths}
    try:
        yield before
    finally:
        for p, h in before.items():
            require(snapshot(p) == h, f"read-only input changed: {p}")


@dataclass(frozen=True)
class Instruction:
    id: int
    text: str
    line: int
    stack: tuple
    op: str
    reads: tuple
    writes: tuple
    kind: str
    memory: str = ""
    counter: str = ""
    fixed: bool = False
    dep_mode: int | None = None


@dataclass(frozen=True)
class Edge:
    src: int
    dst: int
    kind: str
    reason: str
    distance: int = 0
    origin: str = "isa"


@dataclass(frozen=True)
class Group:
    name: str
    ids: tuple
    splittable: bool = True


@dataclass(frozen=True)
class Prediction:
    coverage: str
    interval: float | None
    unit: str
    reason: str


class Advisor(Protocol):
    def propose(self, context: dict) -> list[dict]: ...
