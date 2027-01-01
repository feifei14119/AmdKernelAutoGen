"""Bind the operator's symbolic math to concrete Design problems, including peak search."""
from hashlib import sha256
from pathlib import Path
import sys

# gemm_design.py also runs directly from S1_design/ or an unrelated working directory.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
from S0_algorithm import gemm


def prepare(dtype):
    """Run once before enumeration. The demo dimensions never enter the search."""
    spec = gemm.semantics(dtype)
    if (spec["indices"] != {"A":"it", "B":"tj", "C":"ij"} or
            spec["independent"] != ["i","j"] or spec["reduction"] != "t" or
            spec["initial"] != 0 or spec["accumulator"] != spec["output"]):
        raise ValueError("当前 Design 只支持独立输出、沿 K 归约的 GEMM")
    gemm.example()
    return dict(source="S0_algorithm/gemm.py", source_sha256=sha256(Path(gemm.__file__).read_bytes()).hexdigest(),
                semantics=spec)


def validate(plan):
    from gemm_pipeline import frozen_digest

    record = plan.get("algorithm")
    digest = plan["automatic"].get("algorithm_sha256")
    if "algorithm" not in plan and "algorithm_sha256" not in plan["automatic"]:
        return  # pre-Algorithm v3 archives remain readable
    if not record or digest != frozen_digest(record):
        raise ValueError("Algorithm 摘要不一致")
    dtype = plan["problem"]["dtype"]
    # Verify the archived digest above before normalizing the former source path.
    if isinstance(record, dict) and record.get("source") == "algorithm/gemm.py":
        record = dict(record, source="S0_algorithm/gemm.py")
    if record != prepare(dtype) or record["semantics"]["output"] != plan["output_type"]:
        raise ValueError("Algorithm 源码或语义已变化，请重新设计")
    for row in plan["candidates"]:
        p = row["problem"]
        m, n, k = p["m"], p["n"], p["k"]
        ld = gemm.leading_dimensions(m,n,k,p["layout"],p["padding"])
        ir = row["frozen_ir"]
        bm, bn, bk = ir["block_mnk"]
        ops = gemm.useful_ops(m,n,k)
        ref = row["model_reference"]
        if (p["dtype"] != dtype or tuple(p["ld"]) != ld or ir["problem"] != p
                or ir["tiles"] != (k+bk-1)//bk
                or ir["grid"] != ((m+bm-1)//bm)*((n+bn-1)//bn)
                or ref["useful_ops"] != ops or row["model"]["launch"]["useful_ops"] != ops
                or ref["logical_bytes"] != gemm.logical_bytes(m,n,k,dtype)):
            raise ValueError(f"{row['symbol']} 与 Algorithm 的形状、归约或工作量不符")


def report(plan):
    if "algorithm" not in plan:
        return []
    record = plan["algorithm"]
    spec = record["semantics"]
    return [
        "## Algorithm · 算法依据", "",
        f"`{spec['equation']}`。输入 {spec['input']}，从零开始用 {spec['accumulator']} 累加。",
        "沿 M、N 可并行。每个输出依赖 A 的一行和 B 的一列，每个 K 分段读取前一段的部分和，完成归约后写 C。",
        "A 可跨输出列复用，B 可跨输出行复用。逻辑复用不限定物理存储路径或预取深度。",
        f"在 GEMM 根运行 `python3 -B workflow.py algorithm --dtype {spec['input']} "
        f"--layout {plan['problem']['layout']}` 查看教学示例。示例尺寸不限制搜索。",
        f"算法源码 `{record['source']}`，SHA-256 `{record['source_sha256']}`。", "",
    ]
