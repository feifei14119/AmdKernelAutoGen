#!/usr/bin/env bash
# Assemble the independently tested writeback variant, launch it and compare the output with the CPU reference.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
rocm=${ROCM_PATH:-/opt/rocm}
export PATH="$rocm/llvm/bin:$rocm/bin:$PATH"
build=$(mktemp -d)
trap 'rm -f -- "$build/kernel.o" "$build/kernel.co" "$build/host"; rmdir -- "$build"' EXIT
clang -target amdgcn-amd-amdhsa -mcpu=gfx1100 -c gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_2b767ef556129357.s -o "$build/kernel.o"
ld.lld -shared "$build/kernel.o" -o "$build/kernel.co"
hipcc -std=c++17 -O2 --offload-arch=gfx1100 host.cpp -lamd_comgr -o "$build/host"
"$build/host" --verify "$build/kernel.co" gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_2b767ef556129357 fp16 rcr 1152 512 320 320 320 512 48 128 4096 full_tiles 192 64 16 8 8 1
