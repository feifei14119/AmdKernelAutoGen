"""Shared hardware probe utilities, independent of any workload."""

import hashlib
import os
from pathlib import Path

GFX = Path(__file__).resolve().parents[2]
CORE = Path(os.getenv("ROCM_SDK_CORE") or os.getenv("ROCM_PATH") or "/opt/rocm")
LLVM = Path(os.getenv("ROCM_LLVM_BIN") or CORE / "llvm/bin")


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)
