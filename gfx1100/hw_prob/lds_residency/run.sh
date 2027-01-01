#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="${ROCM_PATH:-/opt/rocm}/bin:$PATH"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
hipcc -O3 --offload-arch=gfx1100 -mno-wavefrontsize64 -mno-cumode bench.hip -o "$tmp/probe"
"$tmp/probe" "$@"
