#!/bin/bash
set -eu
cd "$(dirname "$0")"
uv venv --allow-existing --python /usr/bin/python3 .venv
base=https://repo.radeon.com/rocm/manylinux/rocm-rel-7.2
mkdir -p build/wheels
wheel=build/wheels/torch-2.10.0+rocm7.2.0.lw.gitb6ee5fde-cp312-cp312-linux_x86_64.whl
if [[ ! -f "$wheel" || $(stat -c%s "$wheel") != 1654036397 ]]; then
    curl --retry 4 -fsSL -C - -o "$wheel" "$base/torch-2.10.0%2Brocm7.2.0.lw.gitb6ee5fde-cp312-cp312-linux_x86_64.whl"
fi
uv pip install --system-certs --python .venv/bin/python "$wheel" "$base/triton-3.6.0%2Brocm7.2.0.gitba5c1517-cp312-cp312-linux_x86_64.whl" 'transformers==5.6.2' sentencepiece
