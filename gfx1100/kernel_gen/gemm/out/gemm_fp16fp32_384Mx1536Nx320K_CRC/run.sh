#!/usr/bin/env bash
# Assemble the winner, launch it and compare the output with the CPU reference.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
rocm=${ROCM_PATH:-/opt/rocm}
export PATH="$rocm/llvm/bin:$rocm/bin:$PATH"
build=$(mktemp -d)
trap 'rm -f -- "$build/kernel.o" "$build/kernel.co" "$build/host"; rmdir -- "$build"' EXIT
clang -target amdgcn-amd-amdhsa -mcpu=gfx1100 -c gemm_fp16_1tg_4wv_64Mx1_48Nx4_16K_2buff_auto.s -o "$build/kernel.o"
ld.lld -shared "$build/kernel.o" -o "$build/kernel.co"
hipcc -std=c++17 -O2 --offload-arch=gfx1100 host.cpp -lamd_comgr -o "$build/host"
"$build/host" --verify "$build/kernel.co" gemm_fp16_1tg_4wv_64Mx1_48Nx4_16K_2buff_auto fp16 rcr 384 1536 320 320 320 1536 48 128 8192 full_tiles 64 192 16 8 8 4
