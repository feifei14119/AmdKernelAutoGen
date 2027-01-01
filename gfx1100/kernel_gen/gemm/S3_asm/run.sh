#!/usr/bin/env bash
# Generic gfx1100 ASM host entry point with three independent steps:
#   S3_asm/run.sh verify PLAN.json [options]
#   S3_asm/run.sh bench  PLAN.json [options]
#   S3_asm/run.sh ttrace PLAN.json [options]
#   S3_asm/run.sh report PLAN.json --verify V --bench B --ttrace T --output PREFIX
set -euo pipefail
dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
case ${1:-} in
    verify|bench|ttrace|report) ;;
    *)
        for arg in "$@"; do
            if [[ $arg == --offline || $arg == --gpu ]]; then
                exec python3 -B "$dir/../workflow.py" offline --entry asm "$@"
            fi
        done
        echo "ASM requires GPU verification: S3_asm/run.sh --gpu PLAN [--out DIR]" >&2
        exit 2 ;;
esac
rocm=${ROCM_PATH:-/opt/rocm}
export ROCM_PATH="$rocm"
export LD_LIBRARY_PATH="$rocm/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec python3 -B "$dir/bench.py" "$@"
