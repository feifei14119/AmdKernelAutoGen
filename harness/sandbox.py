"""Read-only checkout inside an ephemeral user + PID + network namespace."""
import os
from pathlib import Path
import site
import re
from .snapshot import output_paths


def _mounts(root, writable):
    """Use one mount for atomic publication, including cross-stage renames.

    Existing source branches are separate read-only mounts. Ancestors of
    outputs must permit directory creation. snapshot.verify rejects additions
    outside the declared paths, including ignored files.
    """
    paths = output_paths(root, writable)
    if not paths:
        return []
    if len(paths) == 1:
        base, = paths
        base.mkdir(exist_ok=True, parents=True)
    else:
        base = Path(os.path.commonpath(paths))
        if not base.is_dir():
            raise ValueError("missing output parent")
    result = ["--bind", str(base), str(base)]

    def protect(parent):
        for child in sorted(parent.iterdir()):
            if child.is_symlink():
                raise ValueError(f"linked output sibling: {child}")
            if paths.get(child) is False:
                continue
            if child in paths or any(child in target.parents for target in paths):
                protect(child)
            else:
                result.extend(["--ro-bind", str(child), str(child)])

    if paths.get(base) is not False:
        protect(base)
    return result


def _view(root, sources, revisions, writable):
    """Allowlist independent mounts. No repository parent is bound into this view."""
    mounts = ["--dir", str(root)]
    for name in sources:
        path = root / name
        if (path.resolve(strict=True) != path or not path.is_relative_to(root)
                or path == root or ".git" in path.relative_to(root).parts):
            raise ValueError("unsafe source mount")
        mounts += ["--ro-bind", str(path), str(path)]
    for name in revisions:
        # Libraries use git rev-parse HEAD for build receipts. Supply only the
        # detached revision, without object data, branches, config or history.
        git = root / name / ".git"
        head = git / "HEAD"
        if (head.resolve(strict=True) != head or not head.is_relative_to(root)
                or not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", head.read_text().strip())):
            raise ValueError("need detached dependency revision")
        mounts += ["--dir", str(git / "objects"), "--dir", str(git / "refs"),
                   "--ro-bind", str(head), str(head)]
    for path in output_paths(root, writable):
        if path.exists() and any(path.iterdir()):
            raise ValueError("cold run requires empty output mount")
        path.mkdir(exist_ok=True, parents=True)
        mounts += ["--bind", str(path), str(path)]
    return mounts


def prepare(root, output, argv, writable=(), inputs=(), gpu=False, *, sources=None, revisions=(), ephemeral=False):
    if root.is_symlink() or output.is_symlink():
        raise ValueError("linked sandbox root")
    root, output = root.resolve(strict=True), output.resolve(strict=True)
    if output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError("overlapping sandbox roots")
    bind = ["/usr/bin/bwrap", "--unshare-all", "--unshare-user", "--disable-userns",
            "--die-with-parent", "--clearenv",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--dir", "/run", "--dir", "/var/tmp"]
    for folder in ("/usr", "/etc", "/opt", "/sys"):
        bind += ["--ro-bind", folder, folder]
    for link in ("bin", "sbin", "lib", "lib64"):
        bind += ["--symlink", "usr/" + link, "/" + link]
    if gpu:
        for node in ("/dev/kfd", "/dev/dri"):
            bind += ["--dev-bind", node, node]
    for item in (Path(site.getusersitepackages()), *inputs):
        if item.exists():
            bind += ["--ro-bind", str(item), str(item)]
    bind += ["--tmpfs", str(output)] if ephemeral else ["--bind", str(output), str(output)]
    if sources is None:
        bind += ["--ro-bind", str(root), str(root)]
        bind += _mounts(root, writable)
    else:
        bind += _view(root, sources, revisions, writable)
    env = {"HOME": str(Path.home()), "PATH": "/usr/local/bin:/usr/bin:/bin",
           "LC_ALL": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
           "PYTEST_ADDOPTS": "-p no:cacheprovider", "TMPDIR": "/tmp",
           "XDG_CACHE_HOME": "/tmp/cache", "OMP_NUM_THREADS": "1",
           "GIT_CONFIG_NOSYSTEM": "1", "OPENBLAS_NUM_THREADS": "1"}
    if not gpu:
        env.update(HIP_VISIBLE_DEVICES="", ROCR_VISIBLE_DEVICES="", CUDA_VISIBLE_DEVICES="")
    for k, v in env.items():
        bind += ["--setenv", k, v]
    return bind + ["--chdir", str(root), "--", *argv]
