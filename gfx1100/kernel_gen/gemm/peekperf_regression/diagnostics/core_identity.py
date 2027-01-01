"""Bind a fully audited S5 delivery to its measured pre-writeback core."""

import re
from pathlib import Path

from asm_opt.core import read, require, sha
from S5_isaOpt.diagnostics import online_report


def frozen_core(archive):
    # S5 replays the writeback choice and checks recommended.s against that
    # delivery, including the linked prefix. Core timing belongs to its parent.
    manifest = read(archive / "manifest.json")

    def checked(name):
        path = archive / name
        require(sha(path) == manifest["files"].get(name), f"archive changed: {name}")
        return path

    summary = online_report.verify(archive, raw=True)
    require(summary == read(checked("summary.json")), "summary drift")
    require(summary == read(checked("evidence/summary.json")), "summary drift")
    winner = summary["winner"]
    require(re.fullmatch("[a-f0-9]{64}", winner), "invalid winner")
    job = read(checked("evidence/checkpoint.json"))
    row = None
    for key, stamp in sorted(job["steps"].items()):
        if not key.startswith("round-"):
            continue
        require(Path(key).name == key, "invalid checkpoint key")
        receipt = checked("evidence/" + key)
        require(sha(receipt) == stamp, "measurement receipt drift")
        rec = read(receipt)
        row = next((r for r in [rec["base"], *rec["rows"]] if r["id"] == winner), None)
        if row:
            break
    require(row is not None, "winner is absent from the archived trials")
    symbol = row["symbol"]
    require(re.fullmatch(r"[\w.-]+", symbol) and symbol not in (".", ".."), "invalid symbol")
    require(any(x["winner"] == winner and x["symbol"] == symbol and x.get("eligible", True)
                for x in summary["kernels"]), "unconfirmed design")
    co = checked(f"evidence/{symbol}/{winner}.co")
    src = checked(f"evidence/{symbol}/{winner}.s")
    require(sha(co) == row["plain_sha256"] and
            sha(src) == row["source_sha256"], "winner drift")
    if not job["context"]["config"].get("store_graph"):
        require(sha(checked("recommended.s")) == row["source_sha256"], "unbound source")
    return row, src, co, job["context"]["config"]["policy"]
