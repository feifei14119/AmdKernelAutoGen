#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
export ROCR_VISIBLE_DEVICES=${ROCR_VISIBLE_DEVICES:-0}
exec "${PYTHON:-$HOME/repo/ff-model-play/venv/llm/bin/python}" -B "$@"
