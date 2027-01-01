"""Offline-only automatic scheduler CLI options."""

import argparse
import json
from pathlib import Path

from scheduler.space import Budget


def add_options(parser):
    options = parser.add_argument_group("离线流水调度")
    options.add_argument(
        "--coverage",
        nargs="+",
        choices=("waves_per_tg", "lds_buffers"),
        help="按指定轴的组合分配评估预算，峰值模式默认 waves_per_tg",
    )
    options.add_argument(
        "--group-winners",
        action="store_true",
        help="每个有评分的覆盖组交接一个最佳候选",
    )
    options.add_argument(
        "--scheduler", choices=["auto"], default="auto", help="离线 DAG 宏观上界搜索"
    )
    options.add_argument(
        "--synthesis-space", type=Path, help="合成搜索轴 JSON，配合 --synthesize"
    )
    options.add_argument(
        "--synthesize",
        type=int,
        nargs="?",
        const=6,
        default=0,
        help="每个父项的结构提案数，物理分配另行展开，共享总评估预算",
    )
    options.add_argument(
        "--sweep", action="store_true", help="按评估预算遍历宏观结构，忽略迭代提前停止"
    )
    for key in (
        "structures",
        "evaluations",
        "iterations",
        "patience",
        "beam",
        "efficiency",
        "near",
    ):
        default = getattr(Budget, key)
        options.add_argument(
            "--" + key,
            type=type(default),
            default=default,
            help=f"自动调度 {key}，默认 {default}",
        )
    for key in ("copy-slots", "write-lead", "read-lead"):
        options.add_argument("--" + key, type=int)
    for side in "ab":
        options.add_argument("--path-" + side, choices=["lds", "direct"])
    options.add_argument(
        "--scenarios", type=Path, help="本地 JSON 灵敏度场景。空对象仅保留原始快照"
    )


def configure(parser, args):
    more = {
        k: getattr(args, k)
        for k in ("copy_slots", "write_lead", "read_lead", "path_a", "path_b")
        if getattr(args, k) is not None
    }
    budget = Budget(**{k: getattr(args, k) for k in Budget.__annotations__})
    if (
        min(
            args.structures, args.evaluations, args.iterations, args.patience, args.beam
        )
        < 1
        or not 0 < args.efficiency <= 1
        or not 0 <= args.near <= 1
        or any(v < 0 for v in more.values() if isinstance(v, int))
    ):
        parser.error("无效搜索预算、效率、容差或结构约束")
    return budget, more


def extract_cli(argv):
    from hashlib import sha256

    from design_artifacts import publish_files
    from gemm_pipeline import build_pipeline, render_web, serialize
    from scheduler.artifacts import extract

    parser = argparse.ArgumentParser(
        description="按候选 ID 提取独立冻结 plan，无需重新搜索"
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("symbol")
    parser.add_argument("dest", type=Path)
    args = parser.parse_args(argv)
    plan = extract(args.source, args.symbol)
    payload = json.dumps(plan, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    pipe = serialize(build_pipeline(plan, sha256(payload.encode()).hexdigest()))
    files = {
        args.dest: payload,
        args.dest.with_suffix(".pipeline.json"): pipe,
        args.dest.with_suffix(".pipeline.html"): render_web(pipe),
    }
    if len(files) != 3 or any(p.exists() for p in files):
        parser.error("提取目标须为三个不同的新文件")
    publish_files(files)
    print(f"已提取 {args.symbol} 到 {args.dest}")
