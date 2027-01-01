#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."
dir="${1:-out/llama-hip}"
rocm="${ROCM_PATH:-/opt/rocm}"
cmake -S llama.cpp -B "$dir" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON \
    -DCMAKE_PREFIX_PATH="$rocm" -DCMAKE_HIP_COMPILER="$rocm/llvm/bin/clang++" \
    -DCMAKE_HIP_ARCHITECTURES=gfx1100 -DGGML_HIP=ON -DGGML_HIP_GRAPHS=OFF \
    -DGGML_CUDA_FA=OFF -DLLAMA_BUILD_TESTS=OFF -DLLAMA_BUILD_EXAMPLES=OFF -DLLAMA_BUILD_TOOLS=OFF -DLLAMA_BUILD_SERVER=OFF -DLLAMA_BUILD_COMMON=OFF -DGGML_BUILD_EXAMPLES=OFF -DGGML_BUILD_TESTS=OFF
cmake --build "$dir" --target ggml -j "${JOBS:-3}"
