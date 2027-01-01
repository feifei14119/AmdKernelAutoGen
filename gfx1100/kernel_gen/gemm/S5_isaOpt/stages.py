"""The writeback search consumes a complete, immutable core confirmation."""

from statistics import median
from time import monotonic

from asm_opt.core import digest, read, require, sha

FREEZE = "core-freeze.json"
WRITEBACK = "writeback.json"
PROTOCOL = "store-selection/2"


def core_receipt(root, job, best, stop):
    """Bind the selected program to the entire first-stage evidence, not its ID alone."""
    steps = job["steps"]
    queue = job["context"]["queue"]
    require(best["symbol"] in queue and all(f"{s}.final.json" in steps for s in queue),
            "core confirmation incomplete")
    core = root / best["symbol"] / best["winner"]
    receipts = {k: h for k, h in steps.items() if k.endswith(".final.json") or k.startswith("round-")}
    return dict(schema="core-freeze/1", symbol=best["symbol"], winner=best["winner"],
                cycles=best["cycles"], stop=stop, receipts_sha256=digest(receipts),
                source_sha256=sha(core.with_suffix(".s")), plain_sha256=sha(core.with_suffix(".co")))


def freeze(root, job, best, stop, checkpoint=None):
    """Commit once before generating any store proposals. Resume and audit are read-only."""
    if FREEZE not in job["steps"]:
        require(checkpoint is not None and WRITEBACK not in job["steps"], "missing core freeze")
        start = monotonic()
        checkpoint(FREEZE, core_receipt(root, job, best, stop), start)
    receipt = read(root / FREEZE)
    require(sha(root / FREEZE) == job["steps"][FREEZE]
            and receipt == core_receipt(root, job, best, stop), "frozen core changed")
    return receipt


def store_metrics(panel):
    """Expose separate candidate counts and device cycles for the suffix window."""
    search = panel["search"]
    selected = panel["selected"]
    ids = ["serial", *(r["id"] for r in panel["rows"])]
    require(ids[:2] == ["serial", "serial"] and selected in ids, "wrong writeback selection")
    result = dict(tested=len(ids)-2, generated=search["generated"], pruned=search["pruned"],
                  provisional=panel["provisional"],
                  selected=selected, seconds=panel["seconds"], changed=selected != "serial")
    if panel["panels"]:
        for key, index in (("serial_cycles", 0), ("selected_cycles", ids.index(selected))):
            result[key] = median(sample["p50"] for group in panel["panels"]
                                 for sample in group["samples"][index])
    return result


def verify_output(root, job, best, stop, delivered):
    """Check the cross-stage link even if replay chose the serial fallback."""
    from .core_prefix import verify_binary

    receipt = freeze(root, job, best, stop)
    panel = read(root / WRITEBACK)
    require(panel["schema"] == PROTOCOL and panel["parent"] == best["winner"]
            and panel["freeze_sha256"] == job["steps"][FREEZE]
            and panel["rows"][0]["source_sha256"] == receipt["source_sha256"],
            "writeback is not bound to the confirmed core")
    parent = root / best["symbol"] / best["winner"]
    if panel["selected"] == "serial":
        require(delivered == parent, "serial fallback changed")
    else:
        require(delivered == root / "writeback" / panel["selected"], "wrong writeback path")
        verify_binary(parent.with_suffix(".co"), delivered.with_suffix(".co"),
                      parent.with_suffix(".s").read_text())
    return store_metrics(panel)
