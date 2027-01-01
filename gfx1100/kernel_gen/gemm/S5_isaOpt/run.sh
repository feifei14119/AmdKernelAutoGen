#!/usr/bin/env bash
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
for arg in "$@"; do
    if [[ $arg == --help || $arg == -h ]]; then
        echo "CPU-only: S5_isaOpt/run.sh --offline ASM_OFFLINE_DIR [--out NEW_DIR]"
    fi
    if [[ $arg == --offline ]]; then
        exec python3 -B "$here/../workflow.py" offline --entry isa_opt "$@"
    fi
done
exec python3 -B "$here/optimize.py" "$@"
