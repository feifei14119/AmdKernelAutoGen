"""Shared offline admission for frozen designs and HIP/ASM host launches."""

import argparse
import hashlib
import json
import re
from math import isclose
from pathlib import Path

import algorithm_input
from gemm_types import BYTES, Problem, divup

ABI = ["A:ptr64", "B:ptr64", "C:ptr64", "M:u32", "N:u32", "K:u32", "lda:u32", "ldb:u32", "ldc:u32"]


def constraints(model, problem, pre_shuffle=None, writeback=None):
    elem = BYTES[problem.dtype]
    return dict(
        **({"pre_shuffle": pre_shuffle} if pre_shuffle else {}),
        shape="full_tiles" if model["full_tiles"] else "native_only",
        tile=model["block_mnk"],
        offset_bits=32,
        ld_multiple=[*(width // elem for width in model["global_load_bytes_per_lane"]),
                     writeback["width_B"] // 4 if writeback else 1],
    )


def validate_plan(plan):
    from gemm_pipeline import frozen_digest

    if (
        not isinstance(plan, dict)
        or plan.get("plan_version") != 3
        or plan.get("target") != "gfx1100"
        or plan.get("wave_size") != 32
        or plan.get("abi") != ABI
        or plan.get("objective") not in ("kernel", "steady")
        or plan.get("automatic", {}).get("algorithm") != "macro-bound-v2"
    ):
        raise ValueError("需要当前 gfx1100 wave32 自动调度 plan v3，请重新运行 gemm_design.py")
    check = plan.get("profile_check", {})
    if (
        check.get("status") not in ("ok", "partial")
        or not re.fullmatch("[a-f0-9]{64}", check.get("sha256", ""))
        or frozen_digest(plan["profile"]) != plan.get("profile_sha256")
    ):
        raise ValueError("缺失标定检查或硬件快照摘要不一致")
    rows = plan["candidates"]
    import knowledge_review

    knowledge_review.validate(plan)
    ids = [r["symbol"] for r in rows]
    order = plan["validation_order"]
    if (
        not ids
        or any(not re.fullmatch("s_[a-f0-9]{16}", x) for x in ids)
        or len(set(ids)) != len(ids)
        or ids != plan["design_order"]
        or not order
        or ids[: len(order)] != order
        or rows[0]["problem"] != plan["problem"]
    ):
        raise ValueError("候选 ID、顺序或主问题不一致")
    automatic = plan.get("automatic", {})
    if (automatic.get("coverage", {}).get("peak_only")
            and plan["validation"]["policy"] == "portfolio"):
        peak = automatic["best_rates"]["nominal"]
        if any(r["assessment"]["ranks"]["nominal"] != 1
               or not isclose(r["score_Tops"], peak, rel_tol=1e-10)
               for r in rows[:len(order)]):
            raise ValueError("稳态组合交接仅允许全局名义吞吐并列第一")
    request = plan.get("constraints", {})
    if "wave_range" in request:
        bounds = request["wave_range"]
        if (
            not isinstance(bounds, (list, tuple)) or len(bounds) != 2
            or any(type(x) is not int for x in bounds)
            or not 1 <= bounds[0] <= bounds[1] <= 16
            or request.get("overrides", {}).get("waves_per_tg") != list(range(bounds[0], bounds[1] + 1))
            or any(not bounds[0] <= row["frozen_ir"]["waves_per_tg"] <= bounds[1] for row in rows)
        ):
            raise ValueError("候选与 wave 范围不符")
    from scheduler import product_options
    for row in rows:
        product_options.validate(plan, row, row["frozen_ir"])
    panel = automatic.get("coverage", {}).get("product_controls")
    if panel is not None and plan["validation"]["policy"] != "extracted":
        enabled = {r["symbol"] for r in rows if "control_parent" in r["assessment"]}
        if (set(panel) != enabled or not enabled <= set(order)
                or any(pair["parent"] not in order for pair in panel.values())):
            raise ValueError("Product 对照未完整进入验证队列")
    if request.get("pre_shuffle") and plan["validation"]["policy"] != "extracted":
        pairs = plan["automatic"]["coverage"].get("pre_shuffle", {})
        packed = {row["symbol"] for row in rows if "pre_shuffle" in row["frozen_ir"]}
        if (
            not pairs or not set(pairs).issubset(set(order) - packed)
            or any(set(items) != {"A", "B", "AB"} for items in pairs.values())
            or {v for items in pairs.values() for v in items.values()} != packed
        ):
            raise ValueError("缺少完整的预排布对照")
    algorithm_input.validate(plan)


def launch(row, mnk=None, padding=None):
    spec = row["problem"]
    contract = row["launch_contract"]
    dims = [spec[x] for x in "mnk"] if mnk is None else list(mnk)
    pads = spec["padding"] if padding is None else list(padding)
    if (
        len(dims) != 3
        or len(pads) != 3
        or any(type(x) != int or not 0 < x < 2**31 for x in dims)
        or any(type(x) != int or not 0 <= x < 2**31 for x in pads)
    ):
        raise ValueError("MNK 须为正整数，padding 须为非负整数，均须小于 2^31")
    p = Problem(*dims, spec["dtype"], spec["layout"], tuple(pads))
    problem = dict(spec, m=p.m, n=p.n, k=p.k, padding=pads, ld=list(p.ld))
    bm, bn, bk = contract["tile"]
    if contract["shape"] == "native_only" and problem != spec:
        raise ValueError("带边界的候选只接受冻结尺寸和 padding")
    if contract["shape"] == "full_tiles" and any(x % y for x, y in zip(dims, (bm, bn, bk))):
        raise ValueError(f"整块 kernel 要求 M/N/K 分别为 {bm}/{bn}/{bk} 的正整数倍")
    if any(ld % multiple for ld, multiple in zip(p.ld, contract["ld_multiple"])):
        raise ValueError(f"LD 对齐不满足候选约束 {contract['ld_multiple']}")
    elem = BYTES[p.dtype]
    for i, (rows, cols, width) in enumerate(((p.m, p.k, elem), (p.k, p.n, elem), (p.m, p.n, 4))):
        outer = rows if p.layout[i] == "r" else cols
        stride = p.ld[i] * width
        if p.ld[i] >= 2**31 or stride >= 2**32 or outer * stride > 2**32:
            raise ValueError(f"{'ABC'[i]} 的 LD 或含 padding 的字节偏移超出启动范围")
    grid = divup(p.m, bm) * divup(p.n, bn)
    threads = row["model"]["threads"]
    if not 0 < threads <= 1024 or grid * threads >= 2**32:
        raise ValueError("grid × threads 超出启动范围")
    return dict(
        problem=problem,
        grid=grid,
        threads=threads,
        lds=row["model"]["lds_bytes"],
        shape_overridden=mnk is not None or padding is not None,
    )


def load_candidate(plan_path, kernel_arg=None, mnk_override=None, padding_override=None):
    from gemm_pipeline import build_pipeline

    path = Path(plan_path).resolve()
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    plan = json.loads(raw)
    try:
        validate_plan(plan)
        symbol = kernel_arg or plan["design_order"][0]
        if symbol not in plan["design_order"]:
            raise ValueError(f"需要冻结候选 ID，不能覆盖入口 {symbol}")
        row = plan["candidates"][plan["design_order"].index(symbol)]
        p = row["problem"]
        if (
            p["dtype"] not in BYTES
            or not re.fullmatch("[rc]{3}", p["layout"])
            or plan["output_type"] != algorithm_input.gemm.ACCUMULATOR[p["dtype"]]
        ):
            raise ValueError("dtype、布局或输出类型无效")
        build_pipeline(plan, digest, symbol)
        native = launch(row)
        if native["problem"] != p or native["grid"] != row["model"]["grid"]:
            raise ValueError("冻结的 LD 或 grid 不一致")
        return dict(
            plan_file=str(path),
            plan_sha256=digest,
            output_type=plan["output_type"],
            profile=plan["profile"],
            symbol=symbol,
            kernel_symbol=row["kernel_symbol"],
            model=row["model"],
            **{k: row[k] for k in ("knowledge_review", "epilogue_choices") if k in row},
            **{k: row["frozen_ir"][k] for k in ("writeback",) if k in row["frozen_ir"]},
            tile=row["tile"],
            launch_contract=row["launch_contract"],
            semantic_sha256=row["semantic_sha256"],
            **launch(row, mnk_override, padding_override),
        )
    except (KeyError, IndexError, TypeError, AttributeError, ArithmeticError) as exc:
        raise ValueError(f"冻结计划字段无效 {exc}") from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("plan")
    parser.add_argument("--kernel")
    for name in ("mnk", "padding"):
        parser.add_argument("--" + name, nargs=3, type=int)
    args = parser.parse_args()
    try:
        candidate = load_candidate(args.plan, args.kernel, args.mnk, args.padding)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps({k: v for k, v in candidate.items() if k not in ("profile", "model", "tile")}))
