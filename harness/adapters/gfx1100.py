"""Project entry points. GPU jobs require a disposable, isolated checkout."""
import csv
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path

RESUMABLE = {"mlop"}
GPU_GATES = {"peek", "mlop"}
CPU = ("public", "workflow", "simulator", "mlop_cpu", "model_cpu")


def impact(paths: list[str]) -> list[str]:
    # Unknown changes (including policy and harness edits) fail toward full coverage.
    gates = {"metamorphic"} if paths else set()
    for path in paths:
        parts = Path(path).parts
        if ".." in parts:
            raise ValueError("non-canonical path")
        if parts[:2] == ("gfx1100", "model"):
            gates.update(("model_cpu", "mlop_cpu", "mlop"))
        elif parts[:3] == ("gfx1100", "mlop", "gemm"):
            gates.update(("workflow", "mlop_cpu", "mlop"))
        elif parts[:3] == ("gfx1100", "kernel_gen", "gemm"):
            gates.update(("workflow", "mlop_cpu", *GPU_GATES))
        else:
            gates.update(("research", "public", "workflow", "simulator", "mlop_cpu", *GPU_GATES))
    return sorted(gates)


def commands(root: Path, out: Path) -> dict[str, list[str]]:
    gfx = root.resolve() / "gfx1100"
    out = out.resolve()

    auto = """
if [[ "${GFX1100_CLOCK_POLICY-auto}" != auto || -v GFX1100_STANDARD_MHZ ]]; then
    echo 'conflicting clock policy' >&2
    exit 2
fi
export GFX1100_CLOCK_POLICY=auto
"""

    def gemm(body):
        return ["bash", "-euo", "pipefail", "-c", """
cd "$1/kernel_gen/gemm"
export ROCM_PATH="${ROCM_PATH:-/opt/rocm}"
export PATH="$ROCM_PATH/llvm/bin:$ROCM_PATH/bin:$PATH"
export PYTHONPATH="$PWD:$PWD/S1_design:$1"
study="$1/mlop/gemm/llm_study"
""" + body, "gemm", str(gfx), str(out), str(Path(__file__).resolve().with_name("mlop.py"))]

    return {
        "research": ["python3", "-B", str(Path(__file__).resolve().with_name("research.py")), str(root), str(out)],
        "metamorphic": ["python3", "-B", str(Path(__file__).resolve().with_name("metamorphic.py")), str(root), str(out)],
        "public": ["bash", "-euo", "pipefail", "-c", """
export PYTEST_ADDOPTS='--color=no'
bash "$1/test/check_generalization.sh" "$2/public-report" | tee "$2/public.log"
""", "public", str(gfx), str(out)],
        "workflow": ["bash", "-euo", "pipefail", "-c", """
export PYTEST_ADDOPTS="--color=no --junitxml='$2/workflow.xml'"
bash "$1/test/check_workflow.sh" | tee "$2/workflow.log"
""", "workflow", str(gfx), str(out)],
        "simulator": ["bash", "-ec", 'cd "$1"; python3 -B -m gpu_sim.audit.issue_report --costs > "$2"; cat "$2"',
                      "sim", str(gfx), str(out / "issue-ranking.json")],
        "model_cpu": ["bash", "-euo", "pipefail", "-c", """
export ROCR_VISIBLE_DEVICES='' HIP_VISIBLE_DEVICES='' CUDA_VISIBLE_DEVICES='' HF_HUB_OFFLINE=1
bash "$1/model/Qwen2.5-0.5B/test.sh" --device cpu | tee "$2/model.log"
""", "model", str(gfx), str(out)],
        "mlop_cpu": gemm("""
PYTEST_ADDOPTS= python3 -B -m pytest -q -p no:cacheprovider --color=no --junitxml="$2/mlop_cpu.xml" S3_asm/test/test_dense.py S3_asm/test/test_decode.py \
 S6_bench/external/test_fixed.py "$study"/test_*.py | tee "$2/mlop_cpu.log"
"""),
        "peek": gemm(auto + """
python3 -B workflow.py algorithm
python3 -B workflow.py online fresh --gpu
python3 -B workflow.py online verify
delivery=S5_isaOpt/out/hardware
batch=$(cat S7_report/out/.generated)
[[ "$batch" =~ ^[0-9]+$ ]]
cp "$delivery"/{manifest,summary}.json S7_report/out/.generated \
  "S5_isaOpt/out/online/$batch/audit/evidence/checkpoint.json" "$2/"
python3 -B -m peekperf_regression
"""),
        "mlop": gemm(auto + """
bash S6_bench/external/build_ggml.sh
python3 -B -m S6_bench.external.fixed --build-only
python3 -B -m S6_bench.external.fixed --build-only --llama
python3 -B "$3" "$study" "$2" --gpu
"""),
    }


def validate_measurement(record: dict):
    if not isinstance(record, dict):
        raise ValueError("missing measurement")
    required = dict(protocol="gfx1100-auto-short", clock_policy="AUTO",
                    delay_before_input_ms=5, delay_between_dispatches=0,
                    verified_inputs=True)
    for name, value in required.items():
        if type(record.get(name)) is not type(value) or record[name] != value:
            raise ValueError(name)
    for name in ("workpoint", "workload"):
        if not isinstance(record.get(name), str) or not record[name].strip():
            raise ValueError(name)
    for name in ("ring_size", "actual_warmup"):
        if type(record.get(name)) is not int or record[name] <= 0:
            raise ValueError(name)
    n = record["ring_size"]
    if record["actual_warmup"] != ((127 + n) // n) * n:
        raise ValueError("warmup must be the minimum complete ring count")


def compare(aa, ab, ba):
    """Ordered elapsed-time pairs, from matched runs. A/A defines observed noise."""
    for pair in (aa, ab, ba):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2 or any(
            type(t) not in (int, float) or t <= 0 or not math.isfinite(t) for t in pair
        ):
            raise ValueError("need positive finite AA, AB and BA timings")
    noise = max(aa) / min(aa)
    ratios = (ab[1] / ab[0], ba[0] / ba[1])
    if min(ratios) > noise:
        return "regressed"
    if max(ratios) < 1 / noise:
        return "improved"
    return "unresolved"


def _positive(t):
    return type(t) in (int, float) and math.isfinite(t) and t > 0


def _validate_peek(out):
    manifest = json.loads((out / "manifest.json").read_text())
    batch = (out / ".generated").read_text().strip()
    if not batch.isdecimal() or batch != manifest["batch"]:
        raise ValueError("report and delivery batch mismatch")
    summary = (out / "summary.json").read_bytes()
    if hashlib.sha256(summary).hexdigest() != manifest["files"]["summary.json"]:
        raise ValueError("changed delivery")
    metric = json.loads(summary)
    ctx = json.loads((out / "checkpoint.json").read_text())["context"]
    if "clock_lock" in ctx:
        raise ValueError("lock not allowed")
    for rec in (metric, ctx["config"]):
        if (rec["protocol"] != "rotating-dual-clock-auto5-v3"
                or rec["search_protocol"] != "auto5-search-short-v1"):
            raise ValueError("changed timing protocol")
    if metric["objective"] != "core_sclk" or not all(
        _positive(metric[k]) for k in ("rate", "outer_ns", "cycles")
    ):
        raise ValueError("missing core or external metric")


def prepare_cases(gate, out):
    from . import mlop
    if gate not in RESUMABLE:
        raise ValueError("unsupported checkpoint")
    plans = mlop.budgets()
    mlop.write(out / "budgets.json", plans)
    return {f"case-{i:03d}": plan for i, plan in enumerate(plans, 1)}


def check_case(gate, case, plan):
    from . import mlop
    if gate not in RESUMABLE or not (case / "complete.json").is_file():
        raise ValueError("missing completion marker")
    try:
        return mlop.validate_case(case, plan)
    except (OSError, KeyError, TypeError, IndexError, ArithmeticError, csv.Error, AttributeError) as exc:
        raise ValueError(f"invalid MLOP case {case.name}") from exc


def _validate_mlop(out):
    from . import mlop
    plans = mlop.budgets()
    if mlop.data(out / "budgets.json") != plans or len(list(out.glob("case-*"))) != len(plans):
        raise ValueError("changed budgets or partial reproduction")
    for i, plan in enumerate(plans, 1):
        check_case("mlop", out / f"case-{i:03d}", plan)


def validate_output(gate, out: Path):
    if gate == "research":
        from . import research
        return research.validate(out)
    if gate == "metamorphic":
        from . import metamorphic
        return metamorphic.validate(out)
    try:
        if gate == "peek":
            _validate_peek(out)
        elif gate == "mlop":
            _validate_mlop(out)
        elif gate == "simulator":
            _validate_simulator(out / "issue-ranking.json")
        elif gate == "public":
            _validate_public(out)
        elif gate in {"workflow", "mlop_cpu"}:
            _validate_pytest(out, gate)
        elif gate == "model_cpu":
            log = (out / "model.log").read_text()
            if (not re.search(r"^cpu torch[.]float32 [1-9]\d* parameters$", log, re.M)
                    or not re.search(r"^PASS prefill=128 decode=1 KV=129 \[\d+, \d+\]$", log, re.M)):
                raise ValueError("missing prefill/decode result")
        else:
            raise ValueError(f"unknown gate {gate}")
    except (OSError, KeyError, TypeError, IndexError, OverflowError, csv.Error, AttributeError, ZeroDivisionError, ET.ParseError) as error:
        raise ValueError(f"invalid {gate} evidence: {error}") from error


def _validate_simulator(path):
    data = json.loads(path.read_text())
    split = data["split"]
    if data["matches_current"] is not True or any(
        split["overlap"][key]["overlap"] != 0 for key in ("config", "body", "graph")
    ):
        raise ValueError("forecast drift or split overlap")
    cpu = data["cpu"]
    costs = ("parse_us", "compile_empty_lru_us", "compile_warm_lru_us",
             "estimate_precompiled_us", "steady_precompiled_us")
    if cpu["paths"] != split["train"] + split["holdout"] or not all(
        _positive(cpu[key]) for key in costs
    ):
        raise ValueError("incomplete simulator CPU costs")
    for subset in ("train", "holdout"):
        for scorer in ("estimate", "steady"):
            row = data[subset][scorer]
            counts = row["counts"]
            if (type(row["n"]) is not int or row["n"] != split[subset]
                    or not 0 < counts["complete"] <= counts["groups"] <= row["n"]
                    or not counts.get("all_correct", 0) + counts.get("all_reversed", 0)):
                raise ValueError("incomplete ranking evidence")
            for key, numerator, denominator in (("top2_recall", "best_kept", "complete"),
                                                ("false_prune", "missed", "gains")):
                n, d = counts[numerator], counts[denominator]
                if not 0 <= n <= d or row[key] != (n / d if d else None):
                    raise ValueError(f"inconsistent {key}")


def _pytest_counts(log):
    # Requiring a pure pass summary also rejects skipped and failed subsets.
    return [int(n) for n in re.findall(
        r"^([1-9]\d*) passed(?:, \d+ subtests passed)? in \d+(?:\.\d+)?s(?: \([\d:]+\))?$",
        log, re.M)]


def _validate_pytest(out, gate):
    log = (out / f"{gate}.log").read_text()
    suite, = ET.parse(out / f"{gate}.xml").findall("testsuite")
    cases = suite.findall("testcase")
    if (not cases or _pytest_counts(log) != [len(cases)]
            or int(suite.attrib["tests"]) != len(cases)
            or any(suite.attrib[k] != "0" for k in ("errors", "skipped", "failures"))
            or any(not c.get("name") or not c.get("classname") or len(c) for c in cases)):
        raise ValueError("missing, incomplete or inconsistent pytest evidence")
    if gate == "workflow" and not all(k in log for k in ("Design [", "ISA config ", "peek-perf")):
        raise ValueError("missing workflow dry run")


def _validate_public(out):
    report = out / "public-report"
    counts = _pytest_counts((out / "public.log").read_text())
    boundary, wmma, combined = counts
    for name, expected in (("wmma-tests.log", wmma), ("tests.log", combined)):
        if _pytest_counts((report / name).read_text()) != [expected]:
            raise ValueError("public pytest summary mismatch")
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", (report / "commit").read_text().strip()):
        raise ValueError("invalid public commit")
    generic = json.loads((report / "generic.json").read_text())
    if (generic["scope"] != "generic" or generic["coverage"]["promotion"] is not False
            or generic["split_audit"]["overlap"]["config"]["overlap"] != 0
            or not generic["gates"] or any(type(x) is not bool for x in generic["gates"].values())):
        raise ValueError("invalid isolation report")
    audit = json.loads((report / "schedules.json").read_text())
    measured = audit["measured"]
    if (not audit["model"] or not audit["profile"] or not measured["panels"]
            or not all(p["rows"] for p in measured["panels"])
            or measured["count"] != sum(len(p["rows"]) for p in measured["panels"])):
        raise ValueError("incomplete schedule audit")
    _validate_simulator(report / "issue-ranking.json")


def source_view(root, gate, *, comparison=False):
    """Mount only the fixed-study implementation, never its historical delivery tree."""
    if gate != "mlop":
        return {}
    gfx = Path("gfx1100")
    gemm = gfx / "kernel_gen/gemm"
    study = gfx / "mlop/gemm/llm_study"
    bench = gemm / "S6_bench"
    libs = [bench / "llama.cpp", bench / "rocWMMA"]
    sources = [study / name for name in ("__init__.py", "rematch.py")]
    sources += [bench / name for name in ("__init__.py", "external/fixed.py", "external/fixed.cpp",
                "external/fixed_ggml.h", "pytorch/__init__.py", "pytorch/comparison.py")]
    if comparison:
        sources += [bench / "out/fixed-build", bench / "out/llama-hip/bin"]
    else:
        sources.append(study.parent / "regression/cases.txt")
        sources += [study / name for name in ("serial.py", "table.py", "search.py", "problems.csv",
                                             "context_confirm.py")]
        sources += [gemm / stage / name for stage in ("S1_design", "S2_hip", "S3_asm")
                    for name in ("dense.py", "decode.py")]
        sources += [gemm / name for name in ("S1_design/hw_profile/rx7900xtx.json",
                    "S3_asm/__init__.py", "S3_asm/address_guard.py", "S3_asm/fixed_mode.py",
                    "S3_asm/templates/descriptor.s.inc", "S6_bench/external/build_ggml.sh")]
        for package in ("asm_opt", "gpu_sim"):
            sources.extend(path.relative_to(root) for path in sorted((root / gfx / package).glob("*.py")))
        sources += [libs[0] / name for name in ("CMakeLists.txt", "LICENSE", "cmake", "ggml",
                                              "src", "include", "vendor", "licenses", "app")]
        sources.append(libs[1] / "library/include")
    return dict(sources=sources, revisions=libs)
