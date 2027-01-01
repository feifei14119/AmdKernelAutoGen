#!/usr/bin/env bash
# CPU-only acceptance. Exercise committed sources in a fresh tree without kernel_gen or mlop.
set -euo pipefail
cd "$(dirname "$0")/.."
out=${1:?usage: ./test/check_generalization.sh new-report-directory}
mkdir "$out"
out=$(realpath "$out")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git rev-parse HEAD > "$out/commit"
git archive HEAD hw_prob gpu_sim asm_opt ttrace_tools | tar -C "$work" -xf -
cd "$work"
export PYTHONPATH="$work"
# Exercise even optional imports hidden behind feature flags or TYPE_CHECKING.
python3 -B - <<'BOUNDARY'
import ast
from pathlib import Path

for root in ("hw_prob", "gpu_sim", "asm_opt", "ttrace_tools"):
    for path in Path(root).rglob("*.py"):
        if {"test", "tests"}.intersection(path.parts):
            continue
        for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if {"op", "kernel_gen", "mlop"}.intersection(node.value.split("/")[:-1]):
                    raise SystemExit(f"{path}:{node.lineno}: operator path")
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                modules = [node.module or ""]
                if node.module in ("gfx1100", None):
                    modules.extend(alias.name for alias in node.names)
            else:
                continue
            for name in modules:
                if name.removeprefix("gfx1100.").split(".")[0] in {
                    "ttrace_patch", "op", "kernel_gen", "mlop", "gemm", "asm_opt_plugin", "isa_opt", "peekperf_regression",
                    "S0_algorithm", "S1_design", "S2_hip", "S3_asm",
                    "S4_preSchedule", "S5_isaOpt", "S6_bench", "S7_report"
                }:
                    raise SystemExit(f"{path}:{node.lineno}: operator dependency {name}")
BOUNDARY
(cd hw_prob/wmma_issue/wmma_issue && python3 -B -m pytest -q tests) | tee "$out/wmma-tests.log"
python3 -B -m pytest -q --import-mode=importlib hw_prob/gpu_sim_prob gpu_sim/tests asm_opt/test ttrace_tools/test | tee "$out/tests.log"
python3 -B -m asm_opt.test.schedule_audit --out "$out/schedules.json"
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
