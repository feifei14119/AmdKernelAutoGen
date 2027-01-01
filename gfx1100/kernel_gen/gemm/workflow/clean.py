"""Only handle known GEMM outputs. Standalone defaults to a preview."""

import argparse
import fcntl
import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCHIVES = Path(
    os.environ.get("GEMM_ARCHIVE_DIR", Path.home() / ".local/state/ff-rocm-play/gemm")
).expanduser()
OUTPUTS = (
    "S1_design/plans",
    "S1_design/report",
    "S2_hip/report",
    "S2_hip/.build",
    "S3_asm/.build",
    "S3_asm/report",
    "S3_asm/kernels",
    "S5_isaOpt/runs",
    "S5_isaOpt/out/hardware",
    ".workflow",
    ".ruff_cache",
    ".pytest_cache",
)


@contextmanager
def locked():
    fd = os.open(ROOT, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def check(path):
    if not path.is_relative_to(ROOT) or path.resolve() != path or path.is_symlink():
        raise ValueError("拒绝链接或越界路径 " + str(path))
    if not path.is_dir():
        return
    for link in path.rglob("*"):
        if not link.is_symlink():
            continue
        # Paired runs share a compiled host. Moving the whole cache preserves
        # the link itself. Never admit links to external files or directories.
        if path == ROOT / "S3_asm/.build" and link.name == "host":
            target = link.resolve()
            if target.is_relative_to(path) and target.name == "host" and target.is_file():
                continue
        raise ValueError("输出含符号链接，请检查 " + str(link))


def formal_files(folder):
    """Exclude the independent history when checking the current hardware package."""
    check(folder)
    for p in sorted(folder.iterdir()):
        if p.name == "history" and folder.name=="hardware" and p.is_dir():
            continue
        yield p
        if p.is_dir():
            yield from sorted(p.rglob("*"))


def formal_snapshot(folder):
    from asm_opt.core import digest, sha

    return digest(
        [
            (str(p.relative_to(folder)), sha(p) if p.is_file() else None)
            for p in formal_files(folder)
        ]
    )


def targets():
    portal = ROOT / "S5_isaOpt/out"
    if portal.is_symlink():
        raise ValueError("拒绝链接 " + str(portal))
    paths = [ROOT / x for x in OUTPUTS]
    for pattern in ("S2_hip/gemm_*.hip", "S3_asm/gemm_*.s", "**/__pycache__"):
        paths.extend(p for p in ROOT.glob(pattern) if not p.is_relative_to(portal)
                     and not p.is_relative_to(ROOT / "peekperf_regression"))
    for level in ("S5_isaOpt",):
        folder = ROOT / level / "selected"
        check(folder)
        if folder.is_dir():
            paths.extend(
                p for p in folder.iterdir() if re.fullmatch("[0-9a-f]{64}|versions", p.name)
            )
    result = []
    for path in sorted(set(paths)):
        if path.exists() or path.is_symlink():
            check(path)
            if not any(p in result for p in path.parents):
                result.append(path)
    return result


STAGES = ("S0_algorithm", "S1_design", "S2_hip", "S3_asm", "S4_preSchedule",
          "S5_isaOpt", "S6_bench", "S7_report")


def fresh_targets(mode):
    """A full fresh owns the stage workspaces. Offline owns only its own exports."""
    if mode == "offline":
        paths = [ROOT / "S5_isaOpt/out/offline", ROOT / "S5_isaOpt/out/offline-versions.js"]
        for stage in STAGES[1:4]:
            folder = ROOT / stage / "out"
            if folder.resolve() != folder:
                raise ValueError("linked stage output " + str(folder))
            paths.extend(p for p in folder.glob("isa_opt-*") if re.fullmatch(r"isa_opt-\d+", p.name))
    elif mode in ("online", "manual"):
        paths = [ROOT / stage / "out" for stage in STAGES]
        report = paths[-1]
        if report.exists() and (not report.is_dir() or
                                (any(report.iterdir()) and not (report / ".generated").is_file())):
            raise ValueError("refusing to clear unmanaged report")
        if mode == "manual":
            paths.extend(p for p in targets() if not any(parent in p.parents for parent in paths))
    else:
        raise ValueError("unknown fresh mode")
    result = []
    for path in paths:
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("linked stage output " + str(path))
        if path.exists():
            result.append(path)
    return result


def fresh(mode, *, preview=False, inputs=None):
    paths = fresh_targets(mode)
    if preview:
        print("将归档", *(str(p.relative_to(ROOT)) for p in paths), sep="\n")
        return
    supplied = {key: Path(value).resolve() for key, value in (inputs or {}).items() if value}
    for value in supplied.values():
        if not value.is_file():
            raise ValueError("missing explicit input " + str(value))
    backup = archive(paths, whole_stages=True)
    for key, value in supplied.items():
        if any(value.is_relative_to(p) for p in paths):
            inputs[key] = backup / "files" / value.relative_to(ROOT)
    return backup


def archive(paths, *, whole_stages=False):
    if not paths:
        return None
    for p in paths:
        if whole_stages and p in {ROOT / stage / "out" for stage in STAGES}:
            # Move complete trees, including legacy symlinks, without following them.
            if not p.is_dir() or p.resolve() != p or p.is_symlink():
                raise ValueError("unsafe stage root " + str(p))
        else:
            check(p)
    base = ARCHIVES.resolve()
    if base.is_relative_to(ROOT.parents[2]):
        raise ValueError("归档必须位于仓库外")
    base.mkdir(parents=True, exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=base))
    names = [str(p.relative_to(ROOT)) for p in paths]
    (dest / "inventory.json").write_text(
        json.dumps(dict(root=str(ROOT), paths=names), indent=2) + "\n"
    )
    print("归档目录", dest, flush=True)
    moved = []
    try:
        for p, rel in zip(paths, names, strict=True):
            target = dest / "files" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(p, target)
            moved.append((target, p))
        (dest / "complete").touch()
    except BaseException:
        for target, p in reversed(moved):
            if not p.exists():
                shutil.move(target, p)
        raise
    return dest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--archive", action="store_true")
    mode.add_argument(
        "--purge", action="store_true", help="永久删除列出的产物，包括已跟踪的生成源码"
    )
    args = parser.parse_args()
    with locked():
        items = targets()
        for p in items:
            print(p.relative_to(ROOT))
        print(len(items), "项，包含匹配的已跟踪 kernel 与正式交付目录")
        if args.archive:
            archive(items)
        elif args.purge:
            for p in items:
                if p.is_dir():
                    shutil.rmtree(p)
                else:
                    p.unlink()


if __name__ == "__main__":
    main()
