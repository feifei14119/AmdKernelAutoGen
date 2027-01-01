"""Materialize the portable winner, baseline sources, diagrams and ATT files."""

import json
import re
import shutil
from pathlib import Path


def export_graph(base, dest, symbol, primary):
    asset = dest / "assets" / symbol
    asset.mkdir(parents=True, exist_ok=True)
    graph = "plan.pipeline.html" if symbol == primary else f"plan.{symbol}.pipeline.html"
    shutil.copyfile(base / "design" / graph, asset / "pipeline.html")


def export_baseline(base, dest, winner, sources):
    folder = base / "candidates" / winner["symbol"]
    name = winner["kernel_symbol"]
    out = dest / "baseline"
    out.mkdir()
    for suffix in (".s", ".flat.s"):
        shutil.copyfile(folder / "asm/kernels" / (name + suffix), out / (name + suffix))
    shutil.copyfile(folder / "hip" / (name + ".hip"), out / (name + ".hip"))
    if winner["symbol"] in sources:
        shutil.copyfile(sources[winner["symbol"]], out / "prescheduled.s")
        return "baseline/prescheduled.s"
    return None


def _winner_path(candidate):
    problem = candidate["problem"]
    shape = "_".join(str(int(problem[k])) for k in "mnk")
    packed = candidate["frozen_ir"].get("pre_shuffle") or ""
    suffix = "".join(f"_{side}SF" for side in "AB" if side in packed)
    folder = f"{problem['dtype']}gemm_{shape}{suffix}"
    name = re.sub(r"_[0-9a-f]{16}$", "", candidate["kernel_symbol"])
    if not all(re.fullmatch(r"[A-Za-z0-9_]+", part) for part in (folder, name)):
        raise ValueError("invalid kernel export name")
    return Path(folder) / (name + ".s")


def _delivery_assets(root, delivery, dest, candidate, assembly):
    import shlex

    trace = dest / "ttrace"
    trace.mkdir(exist_ok=True)
    for name in ("ttrace.html", "ttrace.json", "wmma.html", "wmma.json"):
        if name == "ttrace.html":
            html = (delivery / name).read_text(encoding="utf-8")
            (trace / name).write_text(html.replace('href="index.html"', 'href="../index.html#result"'),
                                      encoding="utf-8")
        else:
            shutil.copyfile(delivery / name, trace / name)
    meta = root / "search/winner.att.json"
    if not meta.exists():
        return False
    from S3_asm.bench import host_common_args

    att = json.loads(meta.read_text())
    if (att["kernel_symbol"] != candidate["kernel_symbol"] or
            att["code_object_sha256"] != json.loads((trace / "ttrace.json").read_text())["att_code_object_sha256"]):
        raise ValueError("wrong winner trace")
    folder = Path(att["att"]["directory"]).name
    if not folder.startswith("winner-att-"):
        raise ValueError("unexpected trace folder")
    raw_dir = meta.parent / folder
    raw_files = sorted(raw_dir.rglob("*.att"))
    if raw_dir.is_symlink() or not raw_files:
        raise ValueError("missing raw winner ATT files")
    if any(path.is_symlink() for path in raw_dir.rglob("*")):
        raise ValueError("unexpected symlink in winner trace")
    if any((trace / path.name).exists() for path in raw_dir.iterdir()):
        raise ValueError("winner trace conflicts with report assets")
    shutil.copytree(raw_dir, trace, dirs_exist_ok=True)
    gemm = Path(__file__).resolve().parents[1]
    source = (gemm / "S3_asm/bench.cpp").read_text()
    packing = (gemm / "common/preshuffle.inc").read_text().replace("#pragma once", "")
    bundle = assembly.parent
    launch = dict(candidate, **att["launch"])
    launch["kernel_symbol"] = assembly.stem
    cmd = host_common_args("./host", "--verify", "kernel.co", launch)
    (bundle / "host.cpp").write_text(
        source.replace('#include "../common/preshuffle.inc"', packing))
    script = bundle / "run.sh"
    script.write_text("""#!/usr/bin/env bash
# Assemble the winner, launch it and compare the output with the CPU reference.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
rocm=${ROCM_PATH:-/opt/rocm}
export PATH="$rocm/llvm/bin:$rocm/bin:$PATH"
build=$(mktemp -d)
trap 'rm -f -- "$build/kernel.o" "$build/kernel.co" "$build/host"; rmdir -- "$build"' EXIT
clang -target amdgcn-amd-amdhsa -mcpu=gfx1100 -c """ + shlex.quote(assembly.name) + """ -o "$build/kernel.o"
ld.lld -shared "$build/kernel.o" -o "$build/kernel.co"
hipcc -std=c++17 -O2 --offload-arch=gfx1100 host.cpp -lamd_comgr -o "$build/host"
"$build/host" --verify "$build/kernel.co" """ + shlex.join(cmd[3:]) + "\n")
    script.chmod(0o755)
    return True


def export_winner(root, delivery, dest, winner):
    relative = _winner_path(winner)
    assembly = dest / relative
    assembly.parent.mkdir()
    original = (delivery / "recommended.s").read_bytes()
    assembly.write_bytes(original.replace(winner["kernel_symbol"].encode(), assembly.stem.encode()))
    host = _delivery_assets(root, delivery, dest, winner, assembly)
    return relative, host
