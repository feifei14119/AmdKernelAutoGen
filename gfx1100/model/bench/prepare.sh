#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
git submodule update --init --depth=1 -- llama.cpp transformers
./install.sh
cmake -S llama.cpp -B build -DGGML_HIP=ON -DAMDGPU_TARGETS=gfx1100 \
  -DCMAKE_HIP_ARCHITECTURES=gfx1100 -DCMAKE_PREFIX_PATH=/opt/rocm \
  -DGGML_HIP_ROCWMMA_FATTN=OFF -DGGML_HIP_NO_VMM=ON -DGGML_CCACHE=OFF -DCMAKE_BUILD_TYPE=Release
./build-hip.sh
./adapter.sh
for model in Qwen2.5-0.5B Llama-3.2-1B-Instruct; do
    "${PYTHON:-$HOME/repo/ff-model-play/venv/llm/bin/python}" -B llama.cpp/convert_hf_to_gguf.py \
        "$HOME/models/$model" --outfile "$model.gguf" --outtype bf16
done
