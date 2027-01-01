import subprocess
import sys
import json
import pytest
from harness import core, review


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "candidate"
    root.mkdir()
    home = tmp_path / "trusted"
    home.mkdir()
    (home / "secret").touch()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@test", "commit",
                    "--allow-empty", "-qm", "base"], cwd=root, check=True)
    info = dict(revision=core.git(root,"rev-parse","HEAD"))
    cmd = ["bash", "-ec", 'test ! -e "$1"; tr a-z A-Z', "_", str(home / "secret")]
    suites = {k:[dict(argv=cmd, input=k, expected=k.upper())] for k in ("holdout","blind")}
    return root, home, info, suites


def test_sealed_rotation(project):
    root, home, info, suites = project
    result = review.challenge(home, root, info, suites, 10)
    assert all(x == {"total":1, "passed":1} for x in result.values())
    suites["holdout"][0]["expected"] = "changed"
    suites["holdout"][0]["argv"] = ["cat"]
    with pytest.raises(ValueError, match="regression-only"):
        review.challenge(home, root, info, suites, 10)


@pytest.mark.parametrize("invalid", ["", "  ", None, 7])
def test_no_empty_probe(project, invalid):
    root, home, info, suites = project
    suites["holdout"][0]["input"] = invalid
    with pytest.raises(ValueError, match="nonempty"):
        review.challenge(home, root, info, suites, 10)


def config(label, decision="approve"):
    service = """
import sys, json, pathlib
assert not list(pathlib.Path.cwd().iterdir())
packet = json.load(sys.stdin)
assert 'private-content' not in str(packet)
answer = {k: 'assessed independently' for k in packet['questions']}
print(json.dumps(dict(answer, reviewer=packet['reviewer'], decision=sys.argv[1])))
"""
    suites = {}
    for k in ("holdout", "blind"):
        value = f"private-content-{label}-{k}"
        suites[k] = [dict(argv=["cat"], input=value, expected=value)]
    return dict(reviewer="independent", authors=["developer"], evidence="test",
                command=[sys.executable, "-B", "-c", service, decision], suites=suites)


@pytest.fixture
def reviewed(project):
    root, home, *_ = project
    plan = core.create(home, root, dict(id="task", project="gfx1100", objective="review", base="HEAD"))
    info = core.scope(root, plan)
    assert review.inspect(home, root, "task", config("one"))["status"] == "pass"
    assert review.accepted(home, "task", info, {})
    return root, home, info


def test_raw_evidence(reviewed):
    root, home, info = reviewed
    for p in (home / "reviews").rglob("*"):
        if p.is_file():
            assert b"private-content" not in p.read_bytes()
    for probe in (home / "private").glob("*/case.json"):
        folder = probe.parent
        for name in ("case.json", "result.json", "stdout", "stderr"):
            path = folder / name
            raw = path.read_bytes()
            path.unlink()
            assert not review.accepted(home, "task", info, {})
            path.write_bytes(raw + b" ")
            assert not review.accepted(home, "task", info, {})
            path.write_bytes(raw)
        (folder / "out/extra").touch()
        assert not review.accepted(home, "task", info, {})
        (folder / "out/extra").unlink()
    assert review.accepted(home, "task", info, {})
    assert not review.accepted(home, "task", info, {"workflow":"other"})
    next((home / "reviews").glob("task/*/result.json")).unlink()
    assert not review.accepted(home, "task", info, {})


def test_cannot_pick_review(reviewed):
    root, home, info = reviewed
    assert review.inspect(home, root, "task", config("two", "reject"))["status"] == "fail"
    assert review.inspect(home, root, "task", config("three"))["status"] == "pass"
    assert not review.accepted(home, "task", info, {})
    for result in (home / "reviews").glob("task/*/result.json"):
        if json.loads(result.read_text())["status"] == "fail":
            result.unlink()
    assert not review.accepted(home, "task", info, {})


def test_terminated_review_vetoes_prior_pass(reviewed):
    root, home, info = reviewed
    with pytest.raises(ValueError, match="regression-only"):
        review.inspect(home, root, "task", config("one"))
    assert not review.accepted(home, "task", info, {})
