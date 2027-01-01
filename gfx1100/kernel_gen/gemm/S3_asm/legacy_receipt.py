"""Read pre-S5 writeback receipts only for previously frozen archives."""
from dataclasses import replace
from asm_opt.core import read, require, sha
from S3_asm import gpu_baseline as gpu


def policies(b):
    return [x["policy"] for x in b.cand.get("epilogue_choices", []) if x["eligible"]]


def variant(b, name):
    require(name in policies(b), "unplanned writeback")
    return replace(b, cand=dict(b.cand, writeback_policy=name))


def selected(b, folder):
    path = folder / "writeback.json"
    if not path.exists():
        return b
    from S5_isaOpt.store_selection import decide
    require("knowledge_review" not in b.cand, "early writeback selection is retired")
    doc = read(path)
    names = policies(b)
    choice, results = decide(names, doc["samples"], doc["policy"])
    require(doc["names"] == names and doc["selected"] == choice and results == doc["results"]
            and doc["flat_sha256"][choice] == sha(gpu.sources(folder, b.cand["kernel_symbol"])["flat"]),
            "writeback evidence mismatch")
    return variant(b, choice)
