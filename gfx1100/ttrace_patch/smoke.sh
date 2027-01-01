#!/usr/bin/env bash
# No installation. Use the existing same-dispatch gfx1100 fixture.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
if [[ $# != 2 || $1 != --gpu ]]; then echo "usage: $0 --gpu NEW_DIRECTORY" >&2; exit 2; fi
mkdir "$2"
out=$(realpath "$2")
export HIP_VISIBLE_DEVICES=${HIP_VISIBLE_DEVICES:-0}
exec 9>"/tmp/gfx1100-sim-$(id -u).lock"
flock -n 9
cd "$here/.."
python3 -B - "$out" <<'PY'
from pathlib import Path
import sys
from hw_prob.gpu_sim_prob.att_windows import generate
(Path(sys.argv[1])/'bursts.inc').write_text(generate())
PY
"${ROCM_PATH:-/opt/rocm}/bin/hipcc" -O2 --offload-arch=gfx1100 -I "$out" \
    hw_prob/gpu_sim_prob/streams/bench.hip -o "$out/bench"
"$here/rocprofv3-gfx11" --att-simd-select 0 --att-target-cu 1 --att-shader-engine-mask 63 \
    --kernel-include-regex '^issue_trace$' --kernel-iteration-range '[2-2]' \
    -d "$out/trace" -- "$out/bench" "$out/ticks"
python3 -B "$here/replay.py" --verify-windows --require-patched "$out/trace"
