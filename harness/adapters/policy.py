"""Trusted source classifications for the current gfx1100 project."""
import re
from pathlib import PurePosixPath

PUBLIC = {"asm_opt", "gpu_sim", "hw_prob", "ttrace_tools"}
FORBIDDEN = {"kernel_gen", "mlop", "gemm", "op", "model", "ttrace_patch", "asm_opt_plugin",
             "isa_opt", "peekperf_regression", "S0_algorithm", "S1_design", "S2_hip",
             "S3_asm", "S4_preSchedule", "S5_isaOpt", "S6_bench", "S7_report"}
HISTORY = re.compile(
    r"(?:^|[/\\.\s'\"_-])(?:peekperf_regression|records?|history|historical|pinned|"
    r"final-audit|performance\.csv|kernels\.csv|leaderboard|holdout|blind|golden|"
    r"baseline[_-]results|old[_-]winner|previous[_-]winner)(?:$|[/\\.\s'\"_-])", re.I)
SENSITIVE = re.compile(
    r"tile|\b(?:m|n|k|mnk|v\d+|s\d+)\b|shape|pipeline|winner|candidate|register|"
    r"wmma|prefetch|order|schedule|digest|sha256|fingerprint|problem|permut|\blen\(", re.I)
THRESHOLD = re.compile(
    r"threshold|regress|tolerance|(?:^|_)(?:atol|rtol|epsilon|tolerated|acceptance|"
    r"minimum_warmup|warmup|warm|delay_before_input_ms|gap_us)(?:$|_)|"
    r"max_(?:error|slowdown|regression)|min_(?:speedup|recall|accuracy)", re.I)


def classify(path):
    p = PurePosixPath(path)
    roots = p.parts
    if roots[0] in {"harness", ".github", ".agents", ".codex"} or p.name in {
        "AGENTS.md", ".gitmodules", ".gitattributes", ".gitignore", "pytest.ini", "pyproject.toml",
        "conftest.py", "tox.ini", "setup.cfg", "sitecustomize.py", "usercustomize.py",
    }:
        return "protected"
    if {"test", "tests", "testing"}.intersection(roots) or p.name.startswith("test_") or p.stem.endswith("_test"):
        return "test"
    if ({"audit", "baseline", "reports", "peekperf_regression", "clock_control",
         "holdout", "blind", "golden", "reproduction"}.intersection(roots)
            or p.name in {"validation.py", "workpoint.py", "source_guard.py", "fixed.cpp",
                          "fixed.py", "table.py", "serial.py", "receipt.py", "final-audit.csv",
                          "performance.csv", "problems.csv", "inventory.csv", "kernels.csv"}
            or re.search(r"(?:^|[-_.])(thresholds?|policy|protocol|baseline|reference|"
                         r"verify|golden|acceptance|expected|audit|validation)(?:$|[-_.])", p.name)):
        return "protected"
    if roots[0] == "gfx1100":
        if len(roots) > 1 and roots[1] in PUBLIC:
            return "public"
        if len(roots) > 1 and roots[1] in {"mlop", "kernel_gen"}:
            return "search"
    return "other"


def forbidden(name):
    parts = name.replace("\\", "/").replace(".", "/").strip("/").split("/")
    return bool(FORBIDDEN.intersection(parts))
