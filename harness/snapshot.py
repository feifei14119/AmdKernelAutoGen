"""Local detached source snapshots. Git objects, not the developer's files, are authoritative.

A snapshot is not an OS sandbox. Use a separate security boundary for untrusted
processes. Verification checks the contents at the instant of inspection.
"""
import hashlib
import os
from pathlib import Path
import re
import subprocess


def _git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_NO_REPLACE_OBJECTS="1", GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="file")
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
         "-c", "submodule.recurse=false", *args], cwd=root, env=env)


def _commit(root, revision):
    return _git(root, "rev-parse", "--verify", "--end-of-options",
                revision + "^{commit}").strip().decode("ascii")


def _entries(root, revision):
    for entry in _git(root, "ls-tree", "-rz", revision).split(b"\0"):
        if entry:
            head, name = entry.split(b"\t", 1)
            mode, _, oid = head.split()
            yield mode, oid, name


def _inside(root, name):
    path = root / os.fsdecode(name)
    if ".." in path.parts or path.parent.resolve() != path.parent or not path.is_relative_to(root):
        raise ValueError(f"unsafe source path: {path}")
    return path


def _file(root, path, mode, oid):
    stat = path.lstat()
    if mode == b"120000":
        target = os.readlink(path)
        resolved = path.resolve()
        if (os.path.isabs(target) or not resolved.is_relative_to(root)
                or ".git" in resolved.relative_to(root).parts):
            raise ValueError(f"escaping symlink: {path}")
        data = os.fsencode(target)
    elif mode in (b"100644", b"100755"):
        if (path.is_symlink() or not path.is_file() or stat.st_nlink != 1
                or bool(stat.st_mode & 0o100) != (mode == b"100755")):
            raise ValueError(f"invalid source mode or link: {path}")
        data = path.read_bytes()
    else:
        raise ValueError(f"unknown source mode: {mode}")
    obj = hashlib.new("sha1" if len(oid) == 40 else "sha256")
    obj.update(b"blob %d\0" % len(data))
    obj.update(data)
    if obj.hexdigest().encode() != oid:
        raise ValueError(f"modified source: {path}")
    return hashlib.sha256(data).digest()


def output_paths(root, writable):
    """Validate canonical paths. A terminal /* allows new children only."""
    result = {}
    for prefix in sorted(set(map(str, writable))):
        append = prefix.endswith("/*")
        rel = Path(prefix.removesuffix("/*"))
        if (not rel.parts or rel.is_absolute() or rel.as_posix() != prefix.removesuffix("/*")
                or ".." in rel.parts or ".git" in rel.parts or "*" in str(rel)):
            raise ValueError("invalid output directory")
        directory = root / rel
        if directory.resolve() != directory or (directory.exists() and not directory.is_dir()):
            raise ValueError("invalid output directory")
        if any(directory == p or directory in p.parents or p in directory.parents for p in result):
            raise ValueError("overlapping output directory")
        for entry in directory.rglob("*"):
            if entry.is_symlink():
                # Shared library aliases may reference another generated file.
                target = entry.resolve(strict=True)
                if not target.is_relative_to(directory) or not target.is_file():
                    raise ValueError("unsafe generated link")
            elif not entry.is_dir() and (not entry.is_file() or entry.stat().st_nlink != 1):
                raise ValueError("unsafe generated output")
        result[directory] = append
    return result


def _inspect(root, recursive, writable=(), initial=None):
    writable = sorted(set(map(str, writable)))
    paths = output_paths(root, writable)
    mutable = [p for p, append in paths.items() if not append]
    pinned = set()
    outputs = {}
    gitdir = root / ".git"
    if (gitdir.is_symlink() or not gitdir.is_dir()
            or (gitdir / "objects/info/alternates").exists()):
        raise ValueError("shared or missing Git metadata")
    for entry in gitdir.rglob("*"):
        if entry.is_symlink() or (entry.is_file() and entry.stat().st_nlink != 1):
            raise ValueError("linked Git metadata")
    config = hashlib.sha256((gitdir / "config").read_bytes()).hexdigest()
    if initial and config != initial["config_sha256"]:
        raise ValueError("snapshot Git config changed")
    revision = _commit(root, "HEAD")
    if (gitdir / "HEAD").read_text().strip() != revision:
        raise ValueError("snapshot must be detached")
    tree = _git(root, "rev-parse", revision + "^{tree}").strip().decode("ascii")
    if _git(root, "write-tree").strip().decode("ascii") != tree:
        raise ValueError("index changed")
    digest = hashlib.sha256()
    children = {}
    files = 0
    for mode, oid, name in _entries(root, revision):
        path = _inside(root, name)
        digest.update(mode + b" " + oid + b"\0" + name + b"\0")
        for base, append in paths.items():
            if append and base in path.parents:
                pinned.add(base / path.relative_to(base).parts[0])
        if mode == b"160000":
            if path.is_symlink() or not path.is_dir():
                raise ValueError(f"invalid gitlink: {path}")
            if recursive:
                child = _inspect(path, True, initial=(
                    initial["submodules"][os.fsdecode(name)] if initial else None))
                if child["revision"] != oid.decode("ascii"):
                    raise ValueError(f"wrong submodule revision: {path}")
                children[os.fsdecode(name)] = child
                digest.update(bytes.fromhex(child["source_sha256"]))
            elif any(path.iterdir()):
                raise ValueError(f"unexpected submodule contents: {path}")
        else:
            if any(parent in path.parents for parent in mutable):
                key = os.fsdecode(name)
                outputs[key] = (_file(root, path, mode, oid).hex() if initial is None
                                else initial["outputs"][key])
                digest.update(bytes.fromhex(outputs[key]))
            else:
                digest.update(_file(root, path, mode, oid))
            files += 1
    for name in _git(root, "ls-files", "--others", "-z").split(b"\0"):
        if name:
            path = _inside(root, name)
            if paths.keys().isdisjoint(path.parents) or pinned.intersection(path.parents):
                raise ValueError(f"unexpected untracked file: {name!r}")
    return dict(revision=revision, tree=tree, source_sha256=digest.hexdigest(),
                files=files, writable=writable, outputs=outputs, config_sha256=config,
                include_submodules=recursive, submodules=children)


def _copy(root, dest, commit, recursive):
    if Path(os.fsdecode(_git(root, "rev-parse", "--show-toplevel").rstrip(b"\n"))) != root:
        raise ValueError(f"uninitialized repository: {root}")
    fmt = "sha1" if len(commit) == 40 else "sha256"
    _git(dest, "init", "-q", "--template=", "--object-format=" + fmt)
    # Local upload-pack copies only the pinned objects, with no clone hardlinks,
    # source remotes, shared refs, external submodule URLs or checkout hooks.
    _git(dest, "fetch", "--quiet", "--no-tags", "--depth=1", "--no-recurse-submodules",
         root.as_uri(), commit)
    _git(dest, "checkout", "--quiet", "--detach", commit)
    if recursive:
        _git(dest, "config", "submodule.active", ".")
        for mode, oid, name in _entries(dest, commit):
            if mode == b"160000":
                sub = _inside(root, name)
                if sub.is_symlink():
                    raise ValueError("linked submodule source")
                _copy(sub, _inside(dest, name), oid.decode("ascii"), True)


def freeze(root: Path, dest: Path, revision: str, submodules: bool = True,
           writable: tuple[str, ...] = ()) -> dict:
    """Create a new detached repository, leaving failed copies for diagnosis."""
    root = root.resolve(strict=True)
    if dest.resolve().is_relative_to(root):
        raise ValueError("snapshot must be outside the source")
    commit = _commit(root, revision)
    dest.mkdir(parents=True, exist_ok=False)
    dest = dest.resolve(strict=True)
    _copy(root, dest, commit, submodules)
    manifest = _inspect(dest, submodules, writable)
    if manifest["revision"] != commit:
        raise ValueError("snapshot revision mismatch")
    return manifest


def verify(dest: Path, manifest: dict, writable: tuple[str, ...] = ()) -> None:
    if dest.is_symlink() or _inspect(dest.resolve(strict=True), manifest["include_submodules"],
                                     writable, manifest) != manifest:
        raise ValueError("source snapshot changed")


def worktree(root: Path, name: str, revision: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", name):
        raise ValueError("invalid worktree name")
    root = root.resolve(strict=True)
    base = Path.home() / ".codex" / "worktrees"
    dest = base / name / root.name
    if dest.resolve() != dest or dest.exists():
        raise ValueError("unsafe or occupied worktree path")
    _git(root, "worktree", "add", "--quiet", "--detach", str(dest), _commit(root, revision))
    return dest
