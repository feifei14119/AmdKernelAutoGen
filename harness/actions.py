"""Bounded agent tools over explicit UTF-8 files. Executables come from trusted configuration."""
import difflib
import json
import math
import os
from pathlib import Path
import re
import selectors
import subprocess
import time
import tempfile
import uuid

from . import sandbox, snapshot
from .secrets import guard

_ENV = {"PATH": os.defpath, "LC_ALL": "C.UTF-8"}


def _capture(argv, timeout, stdin=None):
    # Inspect the complete streams in bounded memory before persisting any bytes.
    if stdin is not None and not isinstance(stdin, bytes):
        raise ValueError("stdin must be bytes")
    pending = memoryview(stdin or b"")
    deadline = time.monotonic() + timeout
    logs = {"stdout": bytearray(), "stderr": bytearray()}
    with selectors.DefaultSelector() as streams, subprocess.Popen(
            argv, env=_ENV, stdin=subprocess.PIPE if pending else subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, start_new_session=True) as proc:
        try:
            if pending:
                os.set_blocking(proc.stdin.fileno(), False)
                streams.register(proc.stdin, selectors.EVENT_WRITE, "stdin")
            for name in logs:
                streams.register(getattr(proc, name), selectors.EVENT_READ, name)
            while streams.get_map():
                ready = streams.select(max(0, deadline - time.monotonic()))
                if not ready or time.monotonic() > deadline:
                    raise subprocess.TimeoutExpired(argv, timeout)
                for key, _ in ready:
                    if key.data == "stdin":
                        try:
                            pending = pending[os.write(key.fd, pending[:65536]):]
                        except BrokenPipeError:
                            pending = pending[:0]
                        except BlockingIOError:
                            continue
                        if not pending:
                            streams.unregister(key.fd)
                            proc.stdin.close()
                        continue
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        streams.unregister(key.fd)
                    logs[key.data].extend(chunk)
                    if len(logs[key.data]) > 1024 * 1024:
                        raise ValueError("tool output exceeds one MiB")
            code = proc.wait(timeout=max(0, deadline - time.monotonic()))
            result = dict(status="pass" if code == 0 else "fail", code=code)
        except subprocess.TimeoutExpired:
            result = dict(status="unresolved", code=None, error="timeout")
        finally:
            if proc.poll() is None:
                proc.kill()
    return result, guard({k: v.decode(errors="replace") for k, v in logs.items()})



def _schema(name, description, *args):
    return dict(type="function", function=dict(name=name, description=description,
        parameters=dict(type="object", properties={k: {"type": "string"} for k in args},
                        required=list(args), additionalProperties=False)))


def _path(root, name):
    if not isinstance(name, str) or not name or any(ord(c) < 32 for c in name):
        raise ValueError("invalid file name")
    rel = Path(name)
    if (rel.is_absolute() or rel.as_posix() != name or ".." in rel.parts
            or ".git" in rel.parts or "\\" in name or '"' in name):
        raise ValueError("noncanonical file name")
    path = root / rel
    if (path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1):
        raise ValueError(f"missing, linked or nonregular file: {name}")
    return path


def _read(root, name):
    path = _path(root, name)
    data = path.read_bytes()
    if b"\0" in data:
        raise ValueError("binary input")
    return data.decode()


def _protected(name):
    path = Path(name.lower())
    reserved = {"tests", "test", ".github", ".gitlab", ".harness", "harness", "__pycache__",
                "sitecustomize", "usercustomize"}
    return (not reserved.isdisjoint(path.parts)
            or path.name.startswith(("test_", "test.", "check_", "sitecustomize.", "usercustomize."))
            or path.suffix in {".pth", ".pyc", ".pyo"}
            or path.stem.endswith(("_test", ".test", ".spec"))
            or path.name in {"agents.md", "conftest.py", "pytest.ini", "pyproject.toml",
                             "tox.ini", ".gitattributes", ".gitmodules"})


def _test_inputs(commands):
    """Protect explicit script paths, selectors and Python module resolution."""
    protected = set()
    for argv in commands:
        for i, arg in enumerate(argv):
            target = arg.split("::", 1)[0]
            if not target.startswith("-"):
                protected.add(os.path.normpath(target))
            # Python accepts both -m package.test and -Bmfoo. Also protect
            # package initializers and the module file shadowing a package.
            joined = re.fullmatch(r"-[bBdEiIOPqsSuvx]*m(.+)", target)
            if joined:
                target = joined[1]
            elif not (i and argv[i-1].endswith("m") and argv[i-1].startswith("-")
                      or "unittest" in argv[:i] or "--pyargs" in argv[:i]):
                continue
            parts = target.split(".")
            if not all(x.isidentifier() for x in parts):
                continue
            for depth in range(1, len(parts)+1):
                prefix = "/".join(parts[:depth])
                protected.update((prefix + ".py", prefix + "/__init__.py", prefix + "/__main__.py"))
    return protected


def _diff(original, edited):
    parts = []
    for name in sorted(edited):
        before, after = original[name], edited[name]
        if before == after:
            continue
        parts.append(f"diff --git a/{name} b/{name}\n")
        for line in difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                         f"a/{name}", f"b/{name}"):
            parts.append(line)
            if not line.endswith("\n"):
                parts.append("\n\\ No newline at end of file\n")
    return "".join(parts)


def _materialize(folder, files, executable):
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode())
        path.chmod(0o755 if name in executable else 0o644)


def _restore(original, writable, patch):
    if not isinstance(patch, str) or "\0" in patch:
        raise ValueError("invalid patch")
    if not patch:
        return {}
    guard(patch)
    # Parse untrusted diffs only in an empty namespace with a disposable
    # writable copy. The real checkout only ever sees a regenerated text diff.
    with tempfile.TemporaryDirectory() as tmp:
        src, work = Path(tmp) / "src", Path(tmp) / "work"
        src.mkdir()
        work.mkdir()
        _materialize(work, {k: original[k] for k in writable}, ())
        command = sandbox.prepare(src, work, ["git", "-C", str(work), "apply",
                                  "--no-index", "--whitespace=nowarn", "-"])
        result = subprocess.run(command, input=patch.encode(), capture_output=True, timeout=30, env=_ENV)
        if result.returncode:
            raise ValueError("invalid or out-of-scope patch")
        edited = {name: _read(work, name) for name in writable}
    if _diff(original, edited) != patch:
        raise ValueError("only canonical text changes to writable files are permitted")
    return edited


class Tools:
    schemas = [
        _schema("read", "Read one allowed UTF-8 file.", "path"),
        _schema("search", "Find a literal substring in the allowed files.", "query"),
        _schema("write", "Replace the whole text of one writable file.", "path", "content"),
        _schema("test", "Run one configured test in isolation.", "name"),
        _schema("diff", "Show the current patch."),
        _schema("experiment", "Run one configured CPU experiment in isolation.", "name"),
    ]

    def __init__(self, source, output, config):
        source = Path(source).resolve(strict=True)
        self.output = Path(output).resolve(strict=True)
        if self.output.is_relative_to(source) or source.is_relative_to(self.output):
            raise ValueError("overlapping tool directories")
        files, writable = config["files"], config.get("writable", [])
        if (not isinstance(files, list) or not files or not isinstance(writable, list)
                or not all(isinstance(x, str) for x in files + writable)
                or not set(writable) <= set(files) or len(set(files)) != len(files)):
            raise ValueError("invalid file scope")
        self.writable = set(writable)
        self.commands = {}
        for kind in ("test", "experiment"):
            table = config.get(kind + "s", {})
            if not isinstance(table, dict):
                raise ValueError("invalid command table")
            self.commands[kind] = {}
            for name, argv in table.items():
                if (not isinstance(name, str) or not name or not isinstance(argv, list) or not argv
                        or not all(isinstance(s, str) and "\0" not in s for s in argv) or not argv[0]):
                    raise ValueError("invalid command")
                self.commands[kind][name] = guard(list(argv))
        test_inputs = _test_inputs(self.commands["test"].values())
        if any(_protected(path) or path in test_inputs for path in writable):
            raise ValueError("protected test or policy path")
        self.original = guard({name: _read(source, name) for name in files})
        self.executable = {name for name in files if os.access(source / name, os.X_OK)}
        self.edited = {}
        self.passed = set()

    def patch(self):
        return _diff(self.original, self.edited)

    def restore(self, patch):
        self.passed.clear()
        self.edited = _restore(self.original, self.writable, patch)

    def verified(self):
        return bool(self.passed) and self.passed == self.commands["test"].keys()

    def _run(self, kind, name, timeout):
        argv = self.commands[kind].get(name)
        if not argv or type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("unknown action or invalid timeout")
        if kind == "test":
            self.passed.discard(name)
        folder = self.output / "actions" / uuid.uuid4().hex
        if folder.resolve() != folder:
            raise ValueError("linked action directory")
        folder.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "src"
            src.mkdir()
            _materialize(src, self.original | self.edited, self.executable)
            output = Path(tmp) / "output"
            output.mkdir()
            # No filesystem egress. Only the guarded stdout and stderr survive.
            command = sandbox.prepare(src, output, argv, ephemeral=True)
            result, logs = _capture(command, timeout)
        record = guard(dict(**result, kind=kind, name=name, argv=argv, patch=self.patch()))
        (folder / "result.json").write_text(json.dumps(record, ensure_ascii=False))
        for stream, text in logs.items():
            (folder / stream).write_text(text)
            result[stream] = text[:16384]
        if kind == "test" and result["status"] == "pass":
            self.passed.add(name)
        return json.dumps(result, ensure_ascii=False)

    def call(self, name, arguments, timeout):
        schemas = {s["function"]["name"]: s["function"]["parameters"] for s in self.schemas}
        if (name not in schemas or not isinstance(arguments, dict)
                or set(arguments) != set(schemas[name]["required"])
                or not all(isinstance(x, str) and "\0" not in x for x in arguments.values())):
            raise ValueError("unknown tool or invalid arguments")
        files = self.original | self.edited
        if name == "diff":
            return self.patch()
        if name == "search":
            query = arguments["query"]
            if not query:
                raise ValueError("empty query")
            return "\n".join(f"{p}:{i}: {line}" for p, text in files.items()
                             for i, line in enumerate(text.splitlines(), 1) if query in line)
        if name in ("read", "write"):
            path = arguments["path"]
            if path not in files or (name == "write" and path not in self.writable):
                raise ValueError("file outside tool scope")
            if name == "read":
                return files[path]
            self.edited[path] = guard(arguments["content"])
            self.passed.clear()
            return "ok"
        return self._run(name, arguments["name"], timeout)


def apply(root, revision, patch, config):
    """Apply a validated patch to tracked files without committing or staging."""
    root = Path(root).resolve(strict=True)

    def clean():
        if (snapshot._commit(root, "HEAD") != revision
                or snapshot._git(root, "status", "--porcelain", "--untracked-files=all")):
            raise ValueError("expected clean checkout at exact revision")

    clean()
    if not patch:
        raise ValueError("empty patch")
    with tempfile.TemporaryDirectory() as tmp:
        tools = Tools(root, Path(tmp), config)
        tools.restore(patch)
        # git status alone can be fooled by assume-unchanged / skip-worktree.
        entries = {os.fsdecode(n): (mode, oid) for mode, oid, n in snapshot._entries(root, revision)}
        for name in tools.original:
            if name not in entries:
                raise ValueError("untracked tool input")
            snapshot._file(root, _path(root, name), *entries[name])
        clean()
        checked = tools.patch().encode()
        subprocess.run(["git", "apply", "--whitespace=nowarn", "-"], input=checked,
                       cwd=root, check=True, env={"PATH":os.defpath, "GIT_CONFIG_NOSYSTEM":"1",
                                                "GIT_CONFIG_GLOBAL":os.devnull})
