import subprocess
import pytest
from harness import core


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "candidate"
    home = tmp_path / "home"
    root.mkdir()
    def git(*args):
        subprocess.run(["git", *args], cwd=root, check=True)
    git("init", "-q")
    git("-c", "user.name=demo", "-c", "user.email=a@example.org",
        "commit", "-qm", "base", "--allow-empty")
    return home, root


def test_fail_closed(project):
    home, root = project
    task = dict(id="task", project="gfx1100", base="HEAD", objective="check", requires=["workflow"])
    core.create(home, root, task)
    with pytest.raises(FileExistsError):
        core.create(home, root, task)
    assert not core.status(home, root, "task")["ready"]
    row = core.execute(home, root, "task", "workflow")
    assert row["status"] != "pass"
    assert not core.status(home, root, "task")["ready"]
    (root / "extra").touch()
    with pytest.raises(ValueError):
        core.execute(home, root, "task", "workflow")


def test_invalid_task(project):
    for k in ("../escape", "a/b", ""):
        with pytest.raises(ValueError):
            core.task_path(project[0], k)


def test_managed_cpu_and_failed_receipts(project):
    home, root = project
    script = root / "gfx1100/test/check_workflow.sh"
    script.parent.mkdir(parents=True)
    script.write_text("""
set -eu
test ! -e /dev/kfd
test "$HIP_VISIBLE_DEVICES" = ""
test ! -e "$HOME/.ssh"
test -z "$(git remote)"
if touch ./untrusted 2>/dev/null; then exit 47; fi
echo isolated
""")
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.name=demo", "-c", "user.email=a@example.org",
                    "commit", "-qm", "test"], cwd=root, check=True)
    core.create(home, root, dict(id="managed", project="gfx1100", base="HEAD",
                                 objective="managed", requires=["workflow", "peek"]))
    with pytest.raises(ValueError, match="--gpu"):
        core.execute(home, root, "managed", "peek")
    result = core.execute(home, root, "managed", "workflow", gpu=True)
    row = core.evidence.verify(home, result["id"])
    assert row["code"] == 0
    assert result["status"] == "unresolved"  # no pytest evidence
    assert row["meta"]["reservation"]["kind"] == "cpu"
    assert row["meta"]["snapshot"]["revision"] == row["source"]["commit"]
    assert row["meta"]["verified"] and row["meta"]["tools"]["git"]["sha256"]
    assert not (root.parent / "untrusted").exists()
    assert not core.status(home, root, "managed")["ready"]


def test_postflight_failure_retained(project, monkeypatch):
    home, root = project
    core.create(home, root, dict(id="audit", project="gfx1100", base="HEAD",
                                 objective="managed", requires=["workflow"]))

    def reject(*args, **kwargs):
        raise ValueError("source drift")

    monkeypatch.setattr(core.snapshot, "verify", reject)
    result = core.execute(home, root, "audit", "workflow")
    assert result["status"] == "unresolved"
    assert "source drift" in result["error"]
    row = core.evidence.verify(home, result["id"])
    assert not row["meta"]["verified"]


def test_failed_snapshot_not_executed(project, monkeypatch):
    home, root = project
    core.create(home, root, dict(id="bad", project="gfx1100", base="HEAD",
                                 objective="managed", requires=["workflow"]))

    def reject(*args, **kwargs):
        raise ValueError("invalid snapshot")

    monkeypatch.setattr(core.snapshot, "freeze", reject)
    result = core.execute(home, root, "bad", "workflow")
    assert result["status"] == "unresolved"
    row = core.evidence.verify(home, result["id"])
    assert row["code"] is None and row["error"] == "invalid snapshot"


@pytest.mark.parametrize("change", ["tools", "source"])
def test_changed_scope_or_toolchain(project, monkeypatch, change):
    home, root = project
    core.create(home, root, dict(id="drift", project="gfx1100", base="HEAD",
                                 objective="managed", requires=["workflow"]))
    if change == "tools":
        versions = iter([{"version":1}, {"version":2}])
        monkeypatch.setattr(core.device, "tools", lambda: next(versions))
    else:
        original = core.snapshot.verify

        def verify(*args, **kwargs):
            original(*args, **kwargs)
            (root / "changed").touch()

        monkeypatch.setattr(core.snapshot, "verify", verify)
    result = core.execute(home, root, "drift", "workflow")
    assert result["status"] == "unresolved"
    assert "changed during execution" in result["error"]


def test_reuse_requires_current_toolchain(project, monkeypatch):
    home, root = project
    core.create(home, root, dict(id="reuse", project="gfx1100", base="HEAD",
                                 objective="managed", requires=["workflow"]))
    scope = core.scope(root, core.load(home, "reuse"))
    row = {"id":"experiment", "gate":"workflow", "status":"pass",
           "source":{"commit":scope["revision"]},
           "meta":{"scope":scope, "snapshot":{"revision":scope["revision"]},
                   "tools":{"version":1}, "verified":True, "output":str(home)}}
    monkeypatch.setattr(core.evidence, "history", lambda *_: [row])
    monkeypatch.setattr(core.gfx1100, "validate_output", lambda *_: None)
    monkeypatch.setattr(core.device, "tools", lambda: {"version":1})
    assert core.status(home, root, "reuse")["ready"]
    monkeypatch.setattr(core.device, "tools", lambda: {"version":2})
    assert not core.status(home, root, "reuse")["ready"]


def test_repeat_does_not_erase_failure(project, monkeypatch):
    home, root = project
    core.create(home, root, dict(id="rerun", project="gfx1100", base="HEAD",
                                 objective="managed", requires=["workflow"]))
    scope = core.scope(root, core.load(home, "rerun"))
    rows = [dict(id=str(i), status=status, gate="workflow", meta={"scope":scope})
            for i, status in enumerate(["fail", "pass"])]
    monkeypatch.setattr(core.evidence, "history", lambda *_: rows)
    monkeypatch.setattr(core, "verdict", lambda _, row, tools: row["status"])
    status = core.status(home, root, "rerun")
    assert status["results"]["workflow"] == "fail" and not status["ready"]
    assert status["experiments"]["workflow"] == "0"


def test_regression_library(project):
    from harness import learning
    home, root = project
    core.create(home, root, dict(id="broken", project="gfx1100", base="HEAD",
                                 objective="missing workflow", requires=["workflow"]))
    result = core.execute(home, root, "broken", "workflow")
    records = learning.failures(home, "gfx1100")
    assert records[0]["evidence"] == result["id"]
    replay = learning.replay(home, root, "broken")
    assert replay["status"] != "pass" and replay["covered"] == [result["id"]]
    path = home / "regressions" / (result["id"] + ".json")
    path.write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        learning.failures(home, "gfx1100")
