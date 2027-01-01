#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
g++ -O3 -std=c++17 -shared -fPIC adapter.cpp -Illama.cpp/include -Illama.cpp/ggml/include \
    -Lbuild/bin -Wl,-rpath,'$ORIGIN' -lllama -o build/bin/adapter.so
