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
