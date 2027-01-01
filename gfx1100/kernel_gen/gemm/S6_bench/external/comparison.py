"""Batch-bound S6 comparison of the final ASM and two external GEMM paths."""
import csv
import json
import math
from pathlib import Path
from statistics import median
import subprocess

from S6_bench.pytorch.comparison import digest, identity, receipt, rotation

HERE = Path(__file__).resolve().parent


def signature(spec):
    fields = ("batch", "symbol", "assembly", "problem", "output", "packed", "launch", "logical_bytes")
    return {**{key: spec[key] for key in fields},
            "sources": {name: digest(HERE / name) for name in ("bench.cpp", "run.sh")}}


def summarize(record, spec):
    if record["identity"] != signature(spec):
        raise ValueError("批次、问题、ASM 或测试程序不匹配")
    rows = record["rows"]
    if len(rows) != 36:
        raise ValueError("需要 12 轮三方交错样本")
    arms = [[], [], []]
    for i, row in enumerate(rows):
        r, j = divmod(i, 3)
        arm = (r + j) % 3
        us = float(row["us"])
        if (row["round"], row["arm"]) != (str(r), str(arm)) or not math.isfinite(us) or us <= 0:
            raise ValueError("样本顺序或耗时无效")
        arms[arm].append(us)
    versions = record["versions"]
    if not all(isinstance(versions[k], str) and versions[k]
               for k in ("llama.cpp", "ollama", "rocWMMA", "pin", "device")):
        raise ValueError("缺少设备或版本")
    return dict(versions=versions, arms=[
        dict(us=median(a), bandwidth=spec["logical_bytes"] / (1000 * median(a)), samples=a)
        for a in arms])


def external(root, delivery, candidate, model, output):
    path = receipt(root.name).with_name("external.json")
    if not path.is_file():
        return {"error": "本批次缺少可核验的外部对照记录。需要完整 32×32 输出块，FP16 RCR 输入、FP32 输出。"}
    try:
        return summarize(json.loads(path.read_text()), identity(root, delivery, candidate, model, output))
    except (OSError, KeyError, ValueError, TypeError, OverflowError) as exc:
        return {"error": f"外部对照记录未通过核验。{exc}"}


if __name__ == "__main__":
    import sys
    from S6_bench.pytorch.measure_pair import current
    spec, _ = current()
    if sys.argv[1] == "start":
        versions = {repo: subprocess.check_output(
            ["git", "-C", HERE.parent / repo, "rev-parse", "--short=12", "HEAD"], text=True).strip()
            for repo in ("llama.cpp", "ollama", "rocWMMA")}
        versions["pin"] = (HERE.parent / "ollama/LLAMA_CPP_VERSION").read_text().strip()
        print(json.dumps(dict(identity=signature(spec), versions=versions)))
    else:
        tmp = Path(sys.argv[1])
        record = json.loads((tmp / "start.json").read_text())
        record["versions"]["device"] = (tmp / "device").read_text().strip()
        with (tmp / "results").open() as f:
            record["rows"] = list(csv.DictReader(f))
        summarize(record, spec)
        path = receipt(spec["batch"]).with_name("external.json")
        path.with_suffix(".tmp").write_text(json.dumps(record, indent=2))
        path.with_suffix(".tmp").replace(path)
