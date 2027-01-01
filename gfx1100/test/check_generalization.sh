#!/usr/bin/env bash
# CPU-only acceptance. Exercise committed sources in a fresh tree without kernel_gen or mlop.
set -euo pipefail
cd "$(dirname "$0")/.."
out=${1:?usage: ./test/check_generalization.sh new-report-directory}
mkdir "$out"
out=$(realpath "$out")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git rev-parse "${2:-HEAD}" > "$out/commit"
git archive "${2:-HEAD}" hw_prob gpu_sim asm_opt ttrace_tools test | tar -C "$work" -xf -
cd "$work"
export PYTHONPATH="$work"
python3 -B test/boundary.py
python3 -B -m pytest -q test/test_boundary.py
(cd hw_prob/wmma_issue/wmma_issue && python3 -B -m pytest -q tests) | tee "$out/wmma-tests.log"
python3 -B -m pytest -q --import-mode=importlib hw_prob/gpu_sim_prob gpu_sim/tests asm_opt/test ttrace_tools/test | tee "$out/tests.log"
python3 -B -m asm_opt.test.schedule_audit --out "$out/schedules.json"
python3 -B -m gpu_sim.audit.issue_report --costs > "$out/issue-ranking.json"
python3 -B - "$out" <<'PY'
from pathlib import Path
import sys
from gpu_sim.validation import validate
from gpu_sim.profile import load, save

out = Path(sys.argv[1])
r = validate(load())
save(out / "generic.json", r)
assert r["scope"] == "generic" and not r["coverage"]["promotion"]
assert not r["split_audit"]["overlap"]["config"]["overlap"]
assert not any(Path(name).exists() for name in ("op", "kernel_gen", "mlop"))
print("Generic hardware gates", sum(r["gates"].values()), "/", len(r["gates"]))
print("Unmet gates", [name for name, ok in r["gates"].items() if not ok])
print("This check tests independence and search correctness. Hardware accuracy is reported separately.")
PY
