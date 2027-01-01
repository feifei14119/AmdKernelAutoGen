#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
rev=2a2c557f7bbce28e0430add6a742c05a2129bdc0
repo=${1:-"$PWD/build/rocm-systems"}
mkdir -p build
if [[ ! -e "$repo" && $# == 0 ]]; then
    git init -q "$repo"
    git -C "$repo" remote add origin https://github.com/ROCm/rocm-systems.git
fi
if ! git -C "$repo" cat-file -e "$rev^{commit}" 2>/dev/null; then
    if [[ $# != 0 ]]; then echo "Missing $rev in $repo" >&2; exit 1; fi
    git -C "$repo" fetch --depth=1 --filter=blob:none origin "$rev"
fi
src=$(mktemp -d "$PWD/build/decoder.XXXXXXXX")
git -C "$repo" archive "$rev:projects/rocprof-trace-decoder" | tar -x -C "$src"
patch -d "$src" -p1 --batch --fuzz=0 < "$PWD/gfx11-block-clock.patch"
grep -q "account_block_padding();" "$src/source/gfx11/gfx11token.cpp"
cmake -S "$src" -B "$src/out" -DCMAKE_PREFIX_PATH="${ROCM_PATH:-/opt/rocm}" \
    -DVERSION_MINOR=1 -DBUILD_PYTHON=OFF -DBUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release
cmake --build "$src/out" --target rocprof-trace-decoder -j "${JOBS:-4}"
mkdir -p build/lib
stage=$(mktemp "$PWD/build/lib/.decoder.XXXXXXXX")
install -m 755 "$src/out/lib/librocprof-trace-decoder.so" "$stage"
mv -f "$stage" build/lib/librocprof-trace-decoder.so
echo "$PWD/build/lib"
