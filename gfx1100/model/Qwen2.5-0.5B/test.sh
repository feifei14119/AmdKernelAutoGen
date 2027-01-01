#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
python=${PYTHON:-python3}
if [[ -z ${PYTHON:-} ]] && ! "$python" -c 'import torch, transformers' 2>/dev/null; then
    python="$HOME/repo/ff-model-play/venv/llm/bin/python"
fi
exec "$python" -B "$here/../engine/infer.py" "${here##*/}" "$@"
