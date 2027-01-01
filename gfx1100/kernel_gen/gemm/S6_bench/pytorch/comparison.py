"""Independent whole-kernel comparison. Never read by search or winner selection."""

from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import median

GEMM = Path(__file__).resolve().parents[2]
ORDER = ("asm", "torch", "torch", "asm") * 3


def receipt(batch):
    return GEMM / "S6_bench/out" / batch / "pytorch-pair.json"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def identity(root, delivery, candidate, model, output):
    """The batch alone does not identify the exact native implementation or inputs."""
    ir = candidate["frozen_ir"]
    return dict(batch=root.name, symbol=candidate["kernel_symbol"], problem=candidate["problem"],
                output=output, logical_bytes=model["logical_bytes"], packed=ir.get("pre_shuffle", ""),
                tile_k=ir["block_mnk"][2], assembly=digest(delivery / "recommended.s"),
                launch=json.loads((root / "search/winner.att.json").read_text())["launch"],
                reference=digest(GEMM / "S0_algorithm/report/pytorch.py"),
                timer=digest(Path(__file__).with_name("measure_pair.py")))


def rotation(spec):
    p = spec["problem"]
    useful = spec["logical_bytes"] - 4 * p["m"] * p["n"]
    if spec["output"] != "fp32" or useful != 2 * p["k"] * (p["m"] + p["n"]):
        raise ValueError("需要 16 位输入、FP32 输出及一致的逻辑字节数")
    count = 2 + (192 << 20) // useful
    return count, math.ceil(128 / count) * count


def summarize(record, spec):
    if record["identity"] != spec:
        raise ValueError("批次、实现或输入已变更，需重新配对测量")
    if "error" in record:
        return {"error": str(record["error"])}
    count, warm = rotation(spec)
    if (record["clock"] != "auto" or record["verified"] is not True
            or record["ring"] != count or record["warm"] != warm
            or tuple(row["arm"] for row in record["samples"]) != ORDER):
        raise ValueError("配对测量协议不匹配")
    result = {k: record[k] for k in ("device", "torch_version", "hip_version", "ring", "warm")}
    result["ld"] = spec["problem"]["ld"]
    for arm in ("asm", "torch"):
        samples = [r["ns"] for r in record["samples"] if r["arm"] == arm]
        if not all(math.isfinite(t) and t > 0 for t in samples):
            raise ValueError("无效的整核时间")
        ns = median(samples)
        result[arm] = dict(ns=ns, bandwidth=spec["logical_bytes"] / ns, samples=samples)
    return result


def comparison(root, delivery, candidate, model, output):
    path = receipt(root.name)
    if not path.is_file():
        return {"error": "本批次尚未执行 S6_bench.pytorch.measure_pair 配对测量。"}
    try:
        record = json.loads(path.read_text())
        spec = identity(root, delivery, candidate, model, output)
        # Pre-move receipts signed the same timer with the old absolute import.
        if record["identity"]["timer"] != spec["timer"]:
            source = Path(__file__).with_name("measure_pair.py").read_bytes()
            for module in (b"S6_bench", b"S6_report"):
                old = source.replace(b"from S6_bench.pytorch.comparison import",
                                     b"from " + module + b".comparison import", 1)
                if sha256(old).hexdigest() == record["identity"]["timer"]:
                    spec["timer"] = record["identity"]["timer"]
                    break
        return summarize(record, spec)
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
        return {"error": f"无法验证配对测量记录。{exc}"}
