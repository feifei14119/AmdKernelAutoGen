"""Independent evidence snapshots, written only after a verified cold delivery."""
import gzip
import json
import math
import re
import shutil
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

from asm_opt.core import read, require, save, sha, digest


def comparable(row, other):
    return (other["cold"] and other["metric"].get("eligible", False)
            and other["scope"] == row["scope"]
            and other["metric"].get("search_protocol") == row["metric"].get("search_protocol"))


def directory(problem, rate):
    dtype = problem["dtype"]
    require(re.fullmatch("[A-Za-z0-9]+", dtype) and math.isfinite(rate) and rate > 0,
            "invalid record name")
    return "_".join([dtype, *(str(int(problem[k])) for k in "mnk"), f"{rate:.3f}"])


def snapshots(home):
    for path in sorted((home / "records").glob("*/record.json")):
        if not path.parent.name.startswith("."):
            yield path.parent, read(path)


def previous_positions(home, row):
    pinned = home / "pinned"
    sources = list(snapshots(home))
    if (pinned / "positions.json.gz").is_file():
        sources.append((pinned, read(pinned / "reference.json")))
    for folder, record in sources:
        if record["batch"] == row["batch"]:
            require(record["audit"] == row["audit"], "archive identity drift")
            with gzip.open(folder / "positions.json.gz") as f:
                data = f.read()
            manifest = folder / "audit-manifest.json"
            require(sha(manifest) == row["audit"] and
                    digest(data) == read(manifest)["files"]["positions.json"], "bad position archive")
            return json.loads(data)


def _add(tar, path, name):
    def regular(info):
        require(info.isfile() or info.isdir() or info.islnk(), "unexpected evidence link or device")
        return info
    tar.add(path, arcname=name, filter=regular)


def capture(home, delivery, run, plan, row, history):
    """Copy the winning batch before updating the ledger. Never overwrite a prior record."""
    if not row["cold"] or not row["metric"]["eligible"] or row["scope"]["mode"] != "peek-perf":
        return
    saved = list(snapshots(home))
    for folder, old in saved:
        if old["batch"] == row["batch"]:
            require(old == row, "archived batch changed")
            return folder
    peers = [*history, *(x for _, x in saved)]
    rate = row["metric"]["rate"]
    if any(comparable(row, x) and x["batch"] != row["batch"] and x["metric"]["rate"] >= rate
           for x in peers):
        return
    candidate = next(c for c in read(plan)["candidates"] if c["symbol"] == row["metric"]["symbol"])
    problem = candidate["problem"]
    base = home / "records"
    base.mkdir(parents=True, exist_ok=True)
    dest = base / directory(problem, rate)
    if dest.exists():
        # Two distinct measurements can round to the same displayed throughput.
        dest = base / (dest.name.rsplit("_", 1)[0] + "_" + repr(rate))
    require(not dest.exists(), "record name collision")
    report = home.parent / "S7_report/out"
    require((report / ".generated").read_text().strip() == row["batch"], "wrong report batch")
    with TemporaryDirectory(dir=base, prefix=".saving-") as tmp:
        stage = Path(tmp) / dest.name
        stage.mkdir()
        require(not any(p.is_symlink() for p in report.rglob("*")), "unexpected report link")
        shutil.copytree(report, stage / "report")
        save(stage / "record.json", row)
        shutil.copyfile(run / "audit/manifest.json", stage / "audit-manifest.json")
        with (run / "audit/positions.json").open("rb") as src, gzip.open(stage / "positions.json.gz", "wb") as out:
            shutil.copyfileobj(src, out)
        with tarfile.open(stage / "evidence.tar.gz", "w:gz", compresslevel=5) as tar:
            _add(tar, run, "online/" + run.name)
            for path in sorted(delivery.iterdir()):
                if path.name != "history":
                    _add(tar, path, "hardware/" + path.name)
            pre = home.parent / "S4_preSchedule/out" / run.name
            if pre.is_dir():
                _add(tar, pre, "preschedule")
        save(stage / "sha256.json", {str(p.relative_to(stage)): sha(p)
                                    for p in stage.rglob("*") if p.is_file()})
        stage.rename(dest)
    print("Peek Perf record", dest)
    return dest
