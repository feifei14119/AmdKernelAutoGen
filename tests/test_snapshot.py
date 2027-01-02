import json
import subprocess

import pytest

from harness.snapshot import freeze, verify, worktree


def git(root, *args):
    return subprocess.check_output(
        ["git", "-c", "user.name=local", "-c", "user.email=test@example.org",
         "-c", "protocol.file.allow=always", *args], cwd=root, text=True).strip()


def commit(root):
    git(root, "add", ".")
    git(root, "commit", "-qm", "test")
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "test repo"
    root.mkdir()
    git(root, "init", "-q")
    (root / "file").write_text("base")
    (root / "ref").symlink_to("file")
    (root / ".gitignore").write_text("ignore\n")
    (root / ".gitattributes").write_text("file export-ignore\n")
    commit(root)
    return root


def test_pinned_independent(tmp_path, repo):
    revision = git(repo, "rev-parse", "HEAD")
    (repo / "file").write_text("later")
    commit(repo)
    (repo / "ignore").touch()
    dest = tmp_path / "copy"
    m = freeze(repo, dest, revision)
    assert (dest / "ref").read_text() == "base"
    assert not (dest / "ignore").exists()
    assert not git(dest, "remote")
    assert not git(dest, "branch", "--show-current")
    assert all(f.stat().st_nlink == 1 for f in dest.rglob("*") if f.is_file())
    verify(dest, json.loads(json.dumps(m)))
    git(dest, "update-index", "--assume-unchanged", "file")
    (dest / "file").write_text("changed")
    with pytest.raises(ValueError):
        verify(dest, m)


def test_submodule(tmp_path, repo):
    parent = tmp_path / "parent"
    parent.mkdir()
    git(parent, "init", "-q")
    git(parent, "submodule", "add", "-q", str(repo), "child")
    pin = commit(parent)
    (parent / "child/file").write_text("new")
    commit(parent / "child")
    dest = tmp_path / "copy"
    m = freeze(parent, dest, pin)
    assert (dest / "child/file").read_text() == "base"
    verify(dest, m)
    (dest / "child/file").write_text("edit")
    with pytest.raises(ValueError):
        verify(dest, m)
    bare = tmp_path / "empty"
    n = freeze(parent, bare, pin, False)
    assert not any((bare / "child").iterdir())
    verify(bare, n)


def test_worktree(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    tree = worktree(repo, "trial", "HEAD")
    assert tree == tmp_path / ".codex/worktrees/trial" / repo.name
    assert not git(tree, "branch", "--show-current")
    with pytest.raises(ValueError):
        worktree(repo, "../test", "HEAD")


def test_escape(tmp_path, repo):
    (repo / "external").symlink_to("../file")
    with pytest.raises(ValueError):
        freeze(repo, tmp_path / "copy", commit(repo))


def test_writable(tmp_path, repo):
    (repo / "out").mkdir()
    (repo / "out/file").write_text("initial")
    dest = tmp_path / "copy"
    m = freeze(repo, dest, commit(repo), writable=("out",))
    assert m["outputs"]["out/file"]
    (dest / "out/file").write_text("new")
    (dest / "out/other").touch()
    verify(dest, m, writable=("out",))
    with pytest.raises(ValueError):
        verify(dest, m, writable=(".",))
    (dest / "outside").touch()
    with pytest.raises(ValueError):
        verify(dest, m, writable=("out",))
    (dest / "outside").unlink()
    (dest / "out/link").symlink_to("../file")
    with pytest.raises(ValueError):
        verify(dest, m, writable=("out",))


def test_ignored_addition(tmp_path, repo):
    dest = tmp_path / "copy"
    manifest = freeze(repo, dest, "HEAD")
    (dest / "ignore").touch()
    with pytest.raises(ValueError):
        verify(dest, manifest)


def test_changed_configuration(tmp_path, repo):
    dest = tmp_path / "copy"
    manifest = freeze(repo, dest, "HEAD")
    git(dest, "config", "core.filemode", "false")
    with pytest.raises(ValueError):
        verify(dest, manifest)


def test_atomic_publication_sandbox(repo, tmp_path):
    from harness.sandbox import prepare

    project = repo / "project"
    (project / "stage").mkdir(parents=True)
    (project / "stage/source.py").write_text("source")
    (project / "archive/old").mkdir(parents=True)
    (project / "archive/old/immutable").write_text("history")
    (project / "delivery").mkdir()
    (project / "delivery/assembly").write_text("first")
    out = tmp_path / "artifacts"
    out.mkdir()
    dest = tmp_path / "snapshot"
    paths = ("project/stage/.build", "project/stage/out", "project/delivery", "project/archive/*")
    manifest = freeze(repo, dest, commit(repo), writable=paths)
    code = """
from pathlib import Path
import errno
assert not Path('/dev/kfd').exists()
assert not Path('/dev/dri').exists()
root = Path('project')
stage = root / 'stage'
for path in [stage / 'source.py', root / 'archive/old/immutable', Path('.git/config')]:
    try:
        path.write_text('changed')
    except OSError as error:
        assert error.errno == errno.EROFS
    else:
        raise AssertionError(path)
assert not (stage / 'out').exists()
build = stage / '.build'
build.mkdir()
(build / 'new').mkdir()
(build / 'new').rename(stage / 'out')
(build / 'host').write_text('replacement')
(build / 'host').replace(root / 'delivery/assembly')
(root / 'archive/new').mkdir()
(root / 'archive/new/record').touch()
(stage / 'out/lib.so.1').touch()
(stage / 'out/lib.so').symlink_to('lib.so.1')
"""
    subprocess.run(prepare(dest, out, ["python3", "-c", code], paths), check=True)
    assert (dest / "project/delivery/assembly").read_text() == "replacement"
    verify(dest, manifest, paths)
    (dest / "project/archive/old/injection").touch()
    with pytest.raises(ValueError):
        verify(dest, manifest, paths)


def test_unsafe_bind(repo, tmp_path):
    from harness.sandbox import prepare

    out = tmp_path / "artifacts"
    out.mkdir()
    (repo / "alias").symlink_to(repo / ".git")
    for path in (".git", "alias", "some/../file", "../escape", "*", "/tmp"):
        with pytest.raises(ValueError):
            prepare(repo, out, ["true"], [path])
