#!/usr/bin/env bash
# Assemble and verify the archived winner using the fixed study host.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
rocm=${ROCM_PATH:-/opt/rocm}
build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT
symbol=decode_l1_p1_w4_u1__b128_guard_v1
"$rocm/llvm/bin/clang" -target amdgcn-amd-amdhsa -mcpu=gfx1100 -c "$symbol.s" -o "$build/kernel.o"
"$rocm/llvm/bin/ld.lld" -shared "$build/kernel.o" -o "$build/kernel.co"
"$rocm/bin/hipcc" -std=c++17 -O3 --offload-arch=gfx1100 -I../../../../kernel_gen/gemm/S6_bench/rocWMMA/library/include host.cpp -lhipblas -o "$build/host"
"$build/host" 32 128 1 2 2 1 rrr 0 fp32 "$build/device" 1 128 128 fp32 "$build/kernel.co" "$symbol" 8 128
echo "Verified $symbol"
