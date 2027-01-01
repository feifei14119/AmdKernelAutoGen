"""Locations used by the self-study tools.

Everything defaults to files inside this package or to the ROCm install named
by the environment, so the package works wherever it is copied.

  SELFSTUDY_TARGET   target architecture; default gfx1100
  SELFSTUDY_KNOWLEDGE  prob-specific sources/configuration; default <project>/knowledge
  SELFSTUDY_ARCH_KNOWLEDGE  shared fallback for source material; default <project>/../knowledge
  SELFSTUDY_RESULTS  results directory (knowledge.json, sizes.json, raw/);
                     default: the bundled ./results. Point it at a writable
                     copy before running study/fit on an installed skill.
  SELFSTUDY_WORK     scratch for kernels and traces; default <tmp>/selfstudy_<target>
  SELFSTUDY_SKILL_OUT  where skill.py writes the skill; default <project>/skills_out/skills/wmma-interleave-<target>
  SELFSTUDY_PROBES   where probes.py archives the probe kernels; default <project>/probes
  SELFSTUDY_OVERWRITE  1 = allow re-measuring cases already recorded in the bundled results
                     (measurements are append-only; rerun into a copy via SELFSTUDY_RESULTS instead)
  ROCM_SDK_CORE      ROCm root with bin/ and lib/; default $ROCM_PATH, then /opt/rocm
  ROCM_SDK_DEVEL     directory whose lib/ holds the ATT decoder; default the
                     sibling _rocm_sdk_devel of a pip ROCm SDK, else ROCM_SDK_CORE
  ROCM_LLVM_BIN      clang / ld.lld / llvm-objdump directory
  HIPCC              compiler used to build the HIP runner on first capture
  SELFSTUDY_RUNNER   prebuilt runner executable (skips the build)
"""
from __future__ import annotations

import gzip
import json
import os
import tempfile
from typing import Optional

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
# Architecture is selected by the outer project, not by a nested Python package.
DEFAULT_TARGET = "gfx1100"
TARGET = os.environ.get("SELFSTUDY_TARGET") or DEFAULT_TARGET
TRIPLE = "amdgcn-amd-amdhsa--" + TARGET
BUNDLED = os.path.join(HERE, "results")
RESULTS = os.environ.get("SELFSTUDY_RESULTS") or BUNDLED
RAW = os.path.join(RESULTS, "raw")
KNOWLEDGE = os.path.join(RESULTS, "knowledge.json")
SIZES = os.path.join(RESULTS, "sizes.json")
WORK = os.environ.get("SELFSTUDY_WORK") or os.path.join(tempfile.gettempdir(), "selfstudy_" + TARGET)
RUNNER_SRC = os.path.join(HERE, "runner.cpp")
SKILL_OUT = os.environ.get("SELFSTUDY_SKILL_OUT")
PROBES_OUT = os.environ.get("SELFSTUDY_PROBES")


def guard_overwrite(what: str, names) -> None:
    """Recorded measurements are append-only: re-measuring them in the bundled results
    needs SELFSTUDY_OVERWRITE=1; the usual way is a copy (SELFSTUDY_RESULTS=/tmp/...)."""
    names = sorted(names)
    if names and os.path.realpath(RESULTS) == os.path.realpath(BUNDLED) and os.environ.get("SELFSTUDY_OVERWRITE") != "1":
        raise SystemExit(
            "{}: {} case(s) already measured in the bundled results ({}{}).\n"
            "Measurements are append-only. Rerun into a copy:\n"
            "  cp -r {} /tmp/res && SELFSTUDY_RESULTS=/tmp/res ...\n"
            "or, when the case definition changed on purpose, set SELFSTUDY_OVERWRITE=1.".format(
                what, len(names), ", ".join(names[:3]), " ..." if len(names) > 3 else "", BUNDLED))


def _first_dir(*cands: Optional[str]) -> Optional[str]:
    return next((c for c in cands if c and os.path.isdir(c)), None)


CORE = os.environ.get("ROCM_SDK_CORE") or os.environ.get("ROCM_PATH") or "/opt/rocm"
DEVEL = os.environ.get("ROCM_SDK_DEVEL") or _first_dir(
    os.path.join(os.path.dirname(CORE.rstrip("/")), "_rocm_sdk_devel")) or CORE
LLVM = os.environ.get("ROCM_LLVM_BIN") or _first_dir(
    os.path.join(CORE, "llvm", "bin"), os.path.join(CORE, "lib", "llvm", "bin"), "/opt/rocm/llvm/bin") \
    or os.path.join(CORE, "llvm", "bin")


def raw_families() -> list:
    """Family names that have a raw/<fam>.json or raw/<fam>.json.gz file."""
    if not os.path.isdir(RAW):
        return []
    names = set()
    for f in os.listdir(RAW):
        if f.endswith(".json"):
            names.add(f[:-5])
        elif f.endswith(".json.gz"):
            names.add(f[:-8])
    return sorted(names)


def raw_path(fam: str) -> str:
    """Existing file for a family, preferring an uncompressed .json; the
    .json.gz path when neither exists (that is what save_raw writes)."""
    plain = os.path.join(RAW, fam + ".json")
    return plain if os.path.exists(plain) else plain + ".gz"


def load_raw(fam: str) -> dict:
    p = raw_path(fam)
    if not os.path.exists(p):
        return {}
    opener = gzip.open if p.endswith(".gz") else open
    with opener(p, "rt") as f:
        return json.load(f)


def save_raw(fam: str, data: dict) -> str:
    os.makedirs(RAW, exist_ok=True)
    p = os.path.join(RAW, fam + ".json.gz")
    with file_lock(os.path.join(RAW, fam + ".lock")):
        old = load_raw(fam)
        for name, record in data.items():
            if name in old and old[name] != record:
                guard_overwrite("study " + fam, [name])
        merged = dict(old, **data)
        atomic_json(p, merged)
        plain = os.path.join(RAW, fam + ".json")
        if os.path.exists(plain):
            os.remove(plain)
    return p


from contextlib import contextmanager
import fcntl
import functools


@contextmanager
def file_lock(filename):
    os.makedirs(os.path.dirname(os.path.abspath(filename)), exist_ok=True)
    with open(filename, "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def atomic_json(filename, data):
    """Readers see either the old complete document or the new complete document."""
    directory = os.path.dirname(os.path.abspath(filename))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".writing-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as raw:
            if filename.endswith(".gz"):
                with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as zipped:
                    zipped.write(json.dumps(data, allow_nan=False).encode())
            else:
                raw.write(json.dumps(data, indent=1, allow_nan=False).encode())
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(tmp, filename)
        directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _merge_records(old, new, prefix=""):
    out = dict(old)
    for key, value in new.items():
        name = prefix + str(key)
        if key in old and isinstance(value, dict) and isinstance(old[key], dict):
            out[key] = _merge_records(old[key], value, name + "/")
        elif key in old and old[key] != value:
            guard_overwrite("measurement " + name, [name])
            out[key] = value
        else:
            out[key] = value
    return out


def save_measurements(filename, data, raw_key=None):
    """Merge under a lock; protect immutable measurements even for direct callers.

    claim_tests has mutable judgments but immutable entries under raw.
    """
    with file_lock(filename + ".lock"):
        old = json.load(open(filename)) if os.path.exists(filename) else {}
        if raw_key:
            merged = dict(old, **data)
            merged[raw_key] = _merge_records(old.get(raw_key, {}), data.get(raw_key, {}))
        else:
            merged = _merge_records(old, data)
        atomic_json(filename, merged)
    return merged


def serialized_gpu(fn):
    @functools.wraps(fn)
    def run(*args, **kwargs):
        filename = os.path.join(tempfile.gettempdir(), "wmma-selfstudy-gpu.lock")
        with open(filename, "a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("another selfstudy GPU task is running; retry after it finishes")
            try:
                return fn(*args, **kwargs)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
    return run
