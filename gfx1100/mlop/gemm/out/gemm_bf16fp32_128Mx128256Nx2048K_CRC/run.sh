#!/usr/bin/env bash
# Assemble and verify the archived winner using the fixed study host.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
rocm=${ROCM_PATH:-/opt/rocm}
build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT
symbol=dense_4x4_w1x1_p2_direct_gm2_aheadB_sk128__b128_guard_v1
"$rocm/llvm/bin/clang" -target amdgcn-amd-amdhsa -mcpu=gfx1100 -c "$symbol.s" -o "$build/kernel.o"
"$rocm/llvm/bin/ld.lld" -shared "$build/kernel.o" -o "$build/kernel.co"
"$rocm/bin/hipcc" -std=c++17 -O3 --offload-arch=gfx1100 -I../../../../kernel_gen/gemm/S6_bench/rocWMMA/library/include host.cpp -lhipblas -o "$build/host"
"$build/host" 128 128256 2048 2 2 1 rcr 0 bf16 "$build/device" 2048 2048 128256 fp32 "$build/kernel.co" "$symbol" 4008 32
echo "Verified $symbol"
