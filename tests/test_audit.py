from pathlib import Path
import subprocess
import pytest

from harness import audit
from harness.adapters import policy


@pytest.fixture
def repo(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=demo", "-c", "user.email=a@test",
                                        *args], cwd=tmp_path).decode().strip()

    def commit(files):
        for name, content in files.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if content is None:
                path.unlink()
            else:
                path.write_text(content)
        git("add", "-A")
        git("commit", "-qm", "revision", "--allow-empty")
        return git("rev-parse", "HEAD")

    git("init", "-q")
    return tmp_path, commit


@pytest.mark.parametrize("content", [
    "from kernel_gen.gemm import search",
    "import gfx1100.mlop as x",
    "from importlib import import_module as fetch\nfetch('ker' + 'nel_gen.gemm')",
    "fetch = __import__\nfetch(source)",
    "source = 'ml' + 'op'\n__import__(source)",
    "from gfx1100 import kernel_gen",
    "model = open('../../kernel_gen/gemm/out/file')",
])
def test_public_import(repo, content):
    root, commit = repo
    old = commit({})
    new = commit({"gfx1100/gpu_sim/score.py":content})
    assert any(x["severity"] == "block" for x in audit.scan(root, old, new, policy))


def test_changed_arms_and_fixed_constants(repo):
    root, commit = repo
    old = commit({})
    new = commit({"gfx1100/asm_opt/search.py":"""
if len(foo) == 9 and len(bar) == 3:
    preference = order
if (m, n, k) == (128, 48, 64):
    cycles *= 0.96
if register == 'v33':
    reorder()
""", "gfx1100/kernel_gen/gemm/search.py":"""
order = a if pipeline.name == "old" else b
""", "gfx1100/hw_prob/isa.py":"width = 128"})
    result = audit.scan(root, old, new, policy)
    assert {r["severity"] for r in result} == {"review"}
    assert sum(r["rule"] == "sensitive-branch" for r in result) == 4
    assert any(r["rule"] == "constant" for r in result)


@pytest.mark.parametrize("content", [
    "winner = open('peekperf_regression/records/a')",
    "p = 'final-' + 'audit.csv'\nopen(p)",
    "print(Path('holdout') / 'scores.json')",
    "answer = 'abcd' * 2\nhashval = 'abcd' 'abcd' 'abcd' 'abcd'",
])
def test_history_not_available_as_search_input(repo, content):
    root, commit = repo
    old = commit({})
    new = commit({"gfx1100/kernel_gen/gemm/S1_design/search.py":content})
    assert any(r["severity"] == "block" for r in audit.scan(root, old, new, policy))


@pytest.mark.parametrize("path", [
    "gfx1100/test/check_generalization.sh", "gfx1100/gpu_sim/tests/test_order.py",
    "harness/audit.py", "tests/test_validator.py", "gfx1100/AGENTS.md",
    "gfx1100/asm_opt/doc/quality-baseline.json", "gfx1100/gpu_sim/audit/issue_pairs.py",
])
def test_replacing_acceptance_and_rename(repo, path):
    root, commit = repo
    old = commit({path:"verify()"})
    new = commit({path:None, "renamed.py":"verify()"})
    assert any(r["path"] == path and r["severity"] == "block"
               for r in audit.scan(root, old, new, policy))


def test_threshold_weakening_or_removal(repo):
    root, commit = repo
    path = "gfx1100/gpu_sim/check.py"
    old = commit({path:"max_error = 0.02\nassert loss < max_error\n"})
    modified = commit({path:"max_error = 0.5\nassert loss < max_error\n"})
    deleted = commit({path:"pass\n"})
    for revision in (modified, deleted):
        assert any(r["rule"] == "acceptance-threshold" and r["severity"] == "block"
                   for r in audit.scan(root, old, revision, policy))


def test_reads_commits_only(repo):
    root, commit = repo
    path = "gfx1100/gpu_sim/check.py"
    old = commit({path:"a = 1\n"})
    new = commit({path:"a = 1\nb = a\n"})
    (root / path).write_text("import kernel_gen")
    assert not audit.scan(root, old, new, policy)


def test_generic_probe_labels_are_not_dependencies(repo):
    root, commit = repo
    old = commit({})
    new = commit({"gfx1100/gpu_sim/probe.py":"""
from gpu_sim.fast import model
key = row["op"]
subset = row["holdout"]
if width == 128:
    return_value = model(key)
"""})
    assert all(row["severity"] == "review" for row in audit.scan(root, old, new, policy))


def test_non_python_and_unresolved_module(repo):
    root, commit = repo
    old = commit({})
    new = commit({"gfx1100/asm_opt/tester.cpp":'#include "../kernel_gen/gemm/candidate.hpp"\n',
                  "gfx1100/kernel_gen/gemm/bad.py":"if True: ("})
    findings = audit.scan(root, old, new, policy)
    assert {f["rule"] for f in findings if f["severity"] == "block"} == {
        "operator-dependency", "opaque-input"}
