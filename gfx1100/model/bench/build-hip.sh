#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/build"
file=ggml/src/ggml-hip/CMakeFiles/ggml-hip.dir
flags=$(sed -n 's/^HIP_FLAGS = //p' "$file/flags.make")
for target in $(awk '/^ggml.*fattn-mma.*ncols1_(32|64)-ncols2_1.cu.o: .*flags.make/ {sub(/:$/,"",$1);print $1}' "$file/build.make");do
    make -f "$file/build.make" "$target" HIP_FLAGS="$flags -O0"
done
cmake --build . --target llama -j"${JOBS:-10}" -- -k
