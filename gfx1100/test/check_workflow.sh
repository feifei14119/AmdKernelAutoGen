#!/usr/bin/env bash
# Run from a clean source tree. No recorded winners, local outputs or GPU needed.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git archive "${1:-HEAD}" -- hw_prob gpu_sim asm_opt ttrace_tools clock_control kernel_gen/gemm mlop/gemm/llm_study/problems.csv |
    tar -C "$work" --exclude='*/peekperf_regression' --exclude='*/out' -xf -
cd "$work/kernel_gen/gemm"
export PYTHONPATH="$PWD:$PWD/S1_design:$work"
export HIP_VISIBLE_DEVICES='' ROCR_VISIBLE_DEVICES=''
test ! -e peekperf_regression
python3 -B workflow.py online fresh --gpu --dry-run
python3 -B -m pytest -q --import-mode=importlib test/test_stage_layout.py test/test_fresh_design.py \
    S5_isaOpt/test/test_source_guard.py S5_isaOpt/test/test_workpoint.py S5_isaOpt/test/test_clock_gate.py \
    S6_bench/external/test_fixed.py test/test_auto_protocol.py
