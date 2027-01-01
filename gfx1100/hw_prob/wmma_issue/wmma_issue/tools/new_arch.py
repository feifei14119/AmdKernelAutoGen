#!/usr/bin/env python3
"""Start the self-study for a new target architecture.

    python3 tools/new_arch.py ARCH [--from gfx1100]

Creates gfx_hw_prob/ARCH/wmma_issue/ from a sibling project with a flat
selfstudy/ package. Copies code and tools only; results, priors and claims
start empty. selfstudy/, theory/, probes/ and skills_out/docs/ have no
architecture subdirectory. Existing destination projects are never replaced.

Put shared manuals/skills in ARCH/knowledge/ and prob-specific sources in
ARCH/wmma_issue/knowledge/; register research sources in the latter SOURCES.md.
The scaffold does not run any project command or validate the new target.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = Path(ROOT).parents[1]
DEFAULT_SOURCE = Path(ROOT).parent.name
SKIP = {"__pycache__", "results"}

TEMPLATE = {
    "schema": "wmma-priors/1",
    "_help": "every key is optional; format and fact kinds: knowledge/README.md",
    "target": {},
    "reference_wmma": "",
    "classes": [],
    "window_x": [],
    "facts": [],
    "notes": [],
}

SOURCES = """# {arch} 先验资料登记

可信度：A = 官方手册 / 设计方资料；B = 硬件团队经验、手工标定；C = 推测、待确认。
分发：yes = 生成 skill 时复制到 skill 的 `assets/knowledge/`；no = 只在本工程中使用（skill 中只引用页码 / 结论）。

| 路径 | 内容 | 来源 | 可信度 | 分发 |
|---|---|---|---|---|
| `priors.json` | 探针配置与待核对结论 | 由以上资料整理 | — | yes |

新增资料时在上表登记一行；理论阶段（`theory/`）引用资料时写这里的路径加页码 / 小节。
"""


def _create(path, text, label):
    if os.path.exists(path):
        print("{} kept".format(label))
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)
    print("{} created (template)".format(label))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("arch")
    ap.add_argument("--from", dest="src", default=DEFAULT_SOURCE,
                    help="source architecture with a flat selfstudy package (default %(default)s)")
    a = ap.parse_args(argv)
    if not all(re.fullmatch(r"gfx[0-9a-f]+", name) for name in (a.arch, a.src)):
        ap.error("ARCH and --from must look like gfx1260")
    src = REPO / a.src / Path(ROOT).name
    dst = REPO / a.arch / Path(ROOT).name
    if os.path.lexists(dst):
        ap.error("{} exists; choose a new project (replacement is not supported)".format(dst))
    source_paths = src / "selfstudy" / "paths.py"
    if not source_paths.is_file():
        ap.error("{} must contain a flat selfstudy/paths.py package".format(src))
    code, count = re.subn(r'^DEFAULT_TARGET = "gfx[0-9a-f]+"$',
                         'DEFAULT_TARGET = "{}"'.format(a.arch),
                         source_paths.read_text(), flags=re.MULTILINE)
    if count != 1:
        ap.error("source paths.py must declare one DEFAULT_TARGET")
    ignore = lambda d, fs: [f for f in fs if f in SKIP or f.endswith(".pyc")]
    # mkdir refuses an existing destination, including the source project itself.
    dst.mkdir(parents=True)
    shutil.copytree(src / "selfstudy", dst / "selfstudy", ignore=ignore)
    (dst / "selfstudy" / "paths.py").write_text(code)
    shutil.copytree(src / "tools", dst / "tools", ignore=ignore)
    for rel in ("selfstudy/results", "theory", "probes", "skills_out/docs", "tests"):
        (dst / rel).mkdir(parents=True, exist_ok=True)
    _create(dst / "knowledge/priors.json", json.dumps(TEMPLATE, indent=1, ensure_ascii=False) + "\n",
            "knowledge/priors.json")
    _create(dst / "knowledge/SOURCES.md", SOURCES.format(arch=a.arch), "knowledge/SOURCES.md")
    _create(dst / "knowledge/README.md",
            "# prob 专属资料\n\npriors.json 保存探针配置，SOURCES.md 登记研究采用的资料与分发规则。\n"
            "来源文件先查本目录，再查 ../knowledge/（相对于项目根目录）。\n"
            "priors 格式与 fact 类型见 selfstudy/priors.py 的文件头（相对于项目根目录）。\n",
            "knowledge/README.md")
    _create(dst / "theory/claims.json",
            json.dumps({"schema": "wmma-claims/1", "target": a.arch, "claims": []}, indent=1) + "\n",
            "theory/claims.json")
    _create(dst / ".gitignore", "__pycache__/\n.pytest_cache/\nknowledge/manual/\ntheory/sources/\n", ".gitignore")
    _create(dst / "README.md", "# {} WMMA 自学骨架\n\n".format(a.arch) +
            "从 {} 复制代码与工具；没有复制测量、原始资料、先验结论或生成的 skill。\n".format(a.src) +
            "selfstudy/、theory/、probes/、skills_out/docs/ 直接放内容，不再嵌套架构目录。\n"
            "先补充资料、理论与目标架构测试，再按需要运行 python3 -m selfstudy.pipeline。\n"
            "发布前需编写 tests/test_selfstudy_{}.py 和 tests/test_framework_regressions.py；\n".format(a.arch) +
            "tests/conftest.py 还需支持 --run-environment-checks，详见来源项目的测试目录。\n"
            "模型规则仍来自来源项目，未在新架构验证。\n", "README.md")
    _create(dst / "AGENTS.md", "# 项目约定\n\n"
            "在用户要求执行前，不运行测试、构建、流水线或 GPU 采集。\n"
            "架构只在项目外层区分；selfstudy/、theory/、probes/、skills_out/docs/ 不建架构子目录。\n"
            "公共资料在 ../knowledge/，prob 配置与研究登记在 knowledge/；已有资料与测量不可改写。\n",
            "AGENTS.md")
    # Shared resources may already serve other probs; only ensure the directory.
    (dst.parent / "knowledge").mkdir(exist_ok=True)
    print("{} created from {} (no project commands executed)".format(dst, src))


if __name__ == "__main__":
    main()
