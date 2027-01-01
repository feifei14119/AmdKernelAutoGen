#!/usr/bin/env bash
# One-shot: compile the tiny HIP property probe if needed, then print hierarchy.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PATH="${ROCM_PATH:-/opt/rocm}/bin:${PATH}"
export LD_LIBRARY_PATH="${ROCM_PATH:-/opt/rocm}/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
# Show every GPU unless the caller already filtered.
exec python3 "$ROOT/print_hierarchy.py" "$@"
