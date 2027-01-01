"""Materialize stage outputs without exposing the writable checkpoint to readers."""
import shutil
import tempfile
from pathlib import Path

from workflow import clean
from asm_opt.core import read, require


def export(bundle):
    online = clean.ROOT / "S5_isaOpt/out/online"
    offline = clean.ROOT / "S5_isaOpt/out/offline/history"
    if bundle.parent.parent == online and bundle.name == "baseline":
        batch = bundle.parent.name
    elif bundle.parent == offline:
        batch = bundle.name
    else:
        return
    for stage in ("design", "hip", "asm"):
        parent = clean.ROOT / {"design": "S1_design", "hip": "S2_hip", "asm": "S3_asm"}[stage] / "out"
        target = parent / batch
        clean.check(target)
        if target.exists():
            continue
        parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            tree = Path(tmp) / "data"
            if stage == "design":
                shutil.copytree(bundle / "design", tree)
            else:
                for candidate in sorted((bundle / "candidates").iterdir()):
                    if not (candidate / stage).is_dir():
                        continue
                    dest = tree / candidate.name
                    shutil.copytree(candidate / stage, dest)
                    if stage == "asm" and (candidate / "writeback.json").is_file():
                        shutil.copy2(candidate / "writeback.json", dest / "writeback.json")
                    for proof in (candidate / "verification").glob("*"):
                        if proof.stem in (("hip",) if stage == "hip" else ("asm", "flat")):
                            (dest / "verification").mkdir(exist_ok=True)
                            shutil.copy2(proof, dest / "verification")
            if tree.exists():
                tree.rename(target)


def publish_report(root, delivery):
    from S7_report.report_web import build
    from S5_isaOpt import source_guard

    require(read(delivery / "manifest.json")["batch"] == root.name, "report batch mismatch")
    dest = clean.ROOT / "S7_report/out"
    clean.check(dest)
    if dest.exists():
        require((dest / ".generated").is_file(), "refusing to replace unmanaged report")
    # Keep staging on the same filesystem without touching watched sources.
    staging = dest.parent / ".build"
    clean.check(staging)
    staging.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=staging) as tmp:
        new = Path(tmp) / "report"
        old = Path(tmp) / "previous"
        assembly, symbol, archive_name = build(root, delivery, new)
        # Restore only the exported symbol before comparing against frozen evidence.
        restored = assembly.read_bytes().replace(assembly.stem.encode(), symbol.encode())
        require((new / "index.html").is_file() and restored ==
                (delivery / "recommended.s").read_bytes(), "report winner mismatch")
        (new / ".generated").write_text(root.name + "\n")
        source_guard.check()
        if dest.exists():
            dest.rename(old)
        try:
            new.rename(dest)
        except BaseException:
            if old.exists():
                old.rename(dest)
            raise
        # Publish the standalone host only. Keep other shapes across fresh runs.
        if assembly.parent != new and (dest / assembly.parent.name / "run.sh").is_file():
            archive = clean.ROOT / "out"
            clean.check(archive)
            archive.mkdir(exist_ok=True)
            target = archive / archive_name
            clean.check(target)
            require(not target.is_symlink(), "linked host archive")
            staged = Path(tmp) / "host"
            shutil.copytree(dest / assembly.parent.name, staged)
            previous = Path(tmp) / "previous-host"
            if target.exists():
                require((target / "run.sh").is_file() and (target / "host.cpp").is_file(),
                        "refusing to replace unmanaged host")
                target.rename(previous)
            try:
                staged.rename(target)
            except BaseException:
                if previous.exists():
                    previous.rename(target)
                raise
    print("Web", dest / "index.html")
