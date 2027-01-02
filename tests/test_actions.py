import json
import os
from pathlib import Path
import subprocess

import pytest

from harness.actions import Tools, apply


@pytest.fixture
def project(tmp_path):
    root, output = tmp_path / "root", tmp_path / "output"
    root.mkdir()
    output.mkdir()
    (root / "code.py").write_text("answer = 1\n")
    (root / "check.py").write_text("""from code import answer
assert answer == 2
print('ok')
""")
    (root / "other").write_text("unrelated")
    (root / "nested").mkdir()
    (root / "nested/some file").write_text("unfinished")
    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=test", "-c", "user.email=t@t", *args],
                                       cwd=root, text=True).strip()
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "initial")
    config = dict(files=["code.py", "check.py", "nested/some file"], writable=["code.py","nested/some file"],
                  tests={"unit":["python3","check.py"], "second":["test","-r","check.py"]},
                  experiments={"version":["python3","-V"]})
    return root, output, config, git("rev-parse", "HEAD")


def test_roundtrip(project):
    root, output, config, rev = project
    t = Tools(root, output, config)
    assert len(t.schemas) == 6
    assert "code.py:1:" in t.call("search", {"query":"answer"}, 2)
    assert json.loads(t.call("test", {"name":"unit"}, 3))["status"] == "fail"
    t.call("write", {"path":"code.py","content":"answer = 2\n"}, 2)
    assert t.call("read", {"path":"code.py"}, 2) == "answer = 2\n"
    assert "Python" in t.call("experiment", {"name":"version"}, 3)
    assert not t.verified()
    for name in config["tests"]:
        assert json.loads(t.call("test", {"name":name}, 3))["code"] == 0
    assert t.verified()
    t.call("write", {"path":"nested/some file", "content":"final"}, 2)
    assert not t.verified()
    patch = t.call("diff", {}, 2)
    second = Tools(root, output, config)
    second.restore(patch)
    assert second.patch() == patch and not second.verified()
    assert (root / "code.py").read_text() == "answer = 1\n"
    apply(root, rev, patch, config)
    assert (root / "code.py").read_text() == "answer = 2\n"
    assert (root / "nested/some file").read_text() == "final"
    with pytest.raises(ValueError):
        apply(root, rev, patch, config)


def test_sandbox(project, monkeypatch):
    root, out, config, _ = project
    monkeypatch.setenv("MY_SECRET", "never-expose-this")
    config["tests"]["isolation"] = ["python3", "-c", """
from pathlib import Path
import os
assert 'MY_SECRET' not in os.environ
assert b'MY_SECRET' not in Path('/proc/1/environ').read_bytes()
assert not Path('other').exists() and not Path('.git').exists()
assert not Path('/dev/kfd').exists()
try:
    Path('check.py').write_text('tamper')
except OSError:
    pass
else:
    raise AssertionError('test writable')
"""]
    assert json.loads(Tools(root,out,config).call("test", {"name":"isolation"}, 3))["status"] == "pass"


def test_guard_before_logs(project):
    root, out, config, _ = project
    config["tests"]["bad"] = ["python3", "-c", "import sys; print('sk' + '-' + 'x'*44,file=sys.stderr)"]
    with pytest.raises(ValueError, match="sensitive"):
        Tools(root, out, config).call("test", {"name":"bad"}, 2)
    assert not any(p.is_file() for p in out.rglob("*"))


def test_disallow(project):
    root, out, config, rev = project
    t = Tools(root,out,config)
    for name, args in (("write", dict(path="check.py",content="")), ("read", dict(path="../other")),
                       ("read", dict(path="other")), ("test", dict(name="unit",argv=["rm"])),
                       ("experiment", dict(name="unit")), ("exec", {})):
        with pytest.raises(ValueError):
            t.call(name, args, 1)
    t.call("write", dict(path="code.py", content="answer = 2\n"), 1)
    patch = t.patch()
    for invalid in (patch.replace("code.py","../escape"), patch.replace("code.py","other"),
                    patch + "diff --git a/code.py b/code.py\nold mode 100644\nnew mode 100755\n",
                    patch.replace("code.py", "check.py")):
        with pytest.raises(ValueError):
            apply(root, rev, invalid, config)
    with pytest.raises(ValueError):
        apply(root, "HEAD", patch, config)
    assert (root / "other").read_text() == "unrelated"
    assert not (root.parent / "escape").exists()


def test_link_and_rules(project):
    root, out, config, _ = project
    (root/"alias").symlink_to("code.py")
    for name in ("alias", "test_code.py", ".git/config", "../secret"):
        with pytest.raises(ValueError):
            Tools(root, out, dict(config,files=[name],writable=[name]))
    os.link(root / "code.py", root / "link")
    with pytest.raises(ValueError):
        Tools(root,out,config)


def test_last_failure_revokes(project):
    root, out, config, _ = project
    config["tests"] = {"wait":["sleep", ".04"]}
    t = Tools(root,out,config)
    t.call("test", {"name":"wait"}, 2)
    assert t.verified()
    assert json.loads(t.call("test", {"name":"wait"}, .01))["status"] == "unresolved"
    assert not t.verified()


def test_explicit_test_entrypoint_is_protected(project):
    root, out, config, _ = project
    with pytest.raises(ValueError, match="protected"):
        Tools(root, out, dict(config, writable=["check.py"]))


def test_dirty_tracked_content_even_when_hidden(project):
    root, out, config, rev = project
    tools = Tools(root, out, config)
    tools.call("write", {"path":"code.py", "content":"answer = 2\n"}, 2)
    subprocess.run(["git", "update-index", "--assume-unchanged", "check.py"], cwd=root, check=True)
    (root / "check.py").write_text("pass\n")
    with pytest.raises(ValueError, match="modified source"):
        apply(root, rev, tools.patch(), config)
    assert (root / "code.py").read_text() == "answer = 1\n"


@pytest.mark.parametrize("name,argv", [
    ("pkg/validate.py", ["python3", "-m", "pkg.validate"]),
    ("pkg/validate.py", ["python3", "-Bmpkg.validate"]),
    ("pkg/__init__.py", ["python3", "-m", "pkg.validate"]),
    ("pkg/validate/__main__.py", ["python3", "-m", "pkg.validate"]),
    ("pkg/validate.py", ["python3", "-m", "unittest", "pkg.validate.Suite"]),
    ("pkg/validate.py", ["pytest", "pkg/validate.py::test_check"]),
    ("harness/core.py", ["true"]),
    ("sitecustomize.py", ["python3", "check.py"]),
    ("pkg/usercustomize.py", ["python3", "check.py"]),
    ("sitecustomize/__init__.py", ["python3", "check.py"]),
])
def test_deny_test_replacement_and_startup_hooks(project, name, argv):
    root, out, _, _ = project
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("raise RuntimeError('must not be replaced')")
    config = dict(files=[name], writable=[name], tests={"unit": argv})
    with pytest.raises(ValueError, match="protected"):
        Tools(root, out, config)


def test_capture_pipes_and_eof():
    from harness.actions import _capture
    # Both sides exceed pipe capacity. Sequential blocking IO would stall.
    payload = b"x" * 262144
    argv = ["python3", "-c", "import sys; print('a'*262144); print(len(sys.stdin.buffer.read()))"]
    result, logs = _capture(argv, 3, stdin=payload)
    assert result["code"] == 0 and logs["stdout"].endswith("262144\n")
    result, logs = _capture(["cat"], 2, stdin=b"")
    assert result["code"] == 0 and logs["stdout"] == ""
