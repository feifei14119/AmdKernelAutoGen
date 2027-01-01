"""Render a self-contained three-page Online report without a web server."""

import json
from pathlib import Path

from S7_report.data import collect


def archive_name(candidate, output):
    """Name by contiguous index (C for row-major, R for column-major)."""
    m, n, k = candidate["problem"]
    layout = "".join({"r": "C", "c": "R"}[x] for x in candidate["layout"].lower())
    packed = candidate.get("packed") or ""
    suffix = "".join(f"_{side}SF" for side in "ABD" if side in packed)
    return f"gemm_{candidate['dtype']}{output}_{m}Mx{n}Nx{k}K_{layout}{suffix}"


def build(root, delivery, dest):
    data, assembly, symbol = collect(root, delivery, dest)
    templates = Path(__file__).with_name("templates")
    html = (templates / "index.html").read_text(encoding="utf-8")
    for name in ("style.css", "design.js", "result.js", "bench.js"):
        html = html.replace("@@" + name + "@@", (templates / name).read_text(encoding="utf-8"))
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False).replace("<", r"\u003c")
    (Path(dest) / "index.html").write_text(html.replace("@@DATA@@", payload), encoding="utf-8")
    winner = next(c for c in data["candidates"] if c["symbol"] == data["winner"]["symbol"])
    return assembly, symbol, archive_name(winner, data["output"])
