#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export ROCR_VISIBLE_DEVICES=0 OMP_NUM_THREADS=4 HF_HUB_OFFLINE=1 HF_HUB_DISABLE_PROGRESS_BARS=1
for group in "custom llama" "hf"; do
for model in Qwen2.5-0.5B Llama-3.2-1B-Instruct; do
    for backend in $group; do
        python=.venv/bin/python
        if [[ $backend != hf ]]; then
            python=${PYTHON:-$HOME/repo/ff-model-play/venv/llm/bin/python}
        fi
        "$python" -B bench.py "$backend" "$model"
    done
done
done
python3 report.py
