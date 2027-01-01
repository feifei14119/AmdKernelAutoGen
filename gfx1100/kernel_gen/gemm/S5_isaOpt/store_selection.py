"""Freeze the core winner, then compare dataflow-proved terminal schedules."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from time import monotonic

from asm_opt.core import read, require, sha, digest
from asm_opt.micro.feedback import paired
from . import store_windows
from .core_prefix import verify_binary
from S5_isaOpt import workpoint


def decide(names, samples, policy):
    """Require a paired win in device cycles and ticks at comparable clocks."""
    require(len(names) == len(samples) and names[0] == "serial", "invalid writeback panel")
    leader = 0
    results = []
    for i in range(1, len(names)):
        a, b = samples[leader], samples[i]
        cycles = paired([x["p50"] for x in a], [x["p50"] for x in b], policy)
        verdict = workpoint.corroborate(cycles, a, b, policy)
        require("outer" in verdict, "missing device ticks")
        results.append(dict(reference=names[leader], trial=names[i], **verdict))
        if workpoint.win(verdict):
            leader = i
    return names[leader], results


def _selection(rows, panels, cfg):
    names = [r["id"] for r in rows]
    if len(names) == 1:
        require(not panels, "unexpected writeback samples")
        return names[0], []
    require(len(panels) == 2, "incomplete store confirmation")
    winners, reports = [], []
    for panel in panels:
        arms = panel["samples"]
        require(all(len(arm) == cfg["blocks"] for arm in arms), "store block count")
        winner, results = decide(names, arms, cfg["policy"])
        winners.append(winner)
        reports.append(results)
    return winners[0] if len(set(winners)) == 1 else names[0], reports


def _paths(root, best, selected):
    if selected == "serial":
        return root / best["symbol"] / best["winner"]
    return root / "writeback" / selected


def run(root, best, space, ctx, device):
    """Freeze one parent. Require independent wins for its suffix and whole kernel."""
    from S3_asm.bench import prepare_code_object
    from .writeback import search

    start = monotonic()
    tmp, _, regression, _, _ = ctx
    cfg = space.cfg
    base = _paths(root, best, "serial")
    source = base.with_suffix(".s").read_text()
    waves = space.mapped.base.pipe["waves_per_tg"]
    require(waves == best["waves"], "store wave count drift")
    jobs, report = search(source, reserved=("v0",), exclusive_output=True, waves=waves)
    dest = root / "writeback"
    if dest.exists():
        dest.rename(root / f"writeback.interrupted-{monotonic()}")
    dest.mkdir()
    seed = dest / "preschedule.s"
    seed.write_text(jobs[0][0] if jobs else source)
    require(sha(seed) == report["preschedule_sha256"], "preschedule drift")
    print("writeback", best["symbol"], len(jobs), "trials", flush=True)
    rows = []
    parent = base.with_suffix(".co")
    for i, (text, proof) in enumerate([(source, None), *jobs]):
        key = f"store{i}" if i else "serial"
        path = _paths(root, best, key)
        co = path.with_suffix(".co")
        if i:
            path.with_suffix(".s").write_text(text)
            with TemporaryDirectory(dir=tmp) as td:
                built = prepare_code_object(space.name, path.with_suffix(".s"), None, Path(td))
                shutil.copyfile(built["code_object"], co)
        prefix = verify_binary(parent, co, source)
        trial = tmp / (key+".co")
        shutil.copyfile(co, trial)
        regression.verify(trial)
        rows.append(dict(id=key, proof=proof, kernel=space.name, m=space.m, n=space.n,
                         k=space.k, waves=waves, rotation=space.rotation, plain_sha256=sha(trial),
                         source_sha256=sha(path.with_suffix(".s")), core_sha256=prefix))
    ids, panels, provisional, results, pilot = [], [], "serial", [], []
    if jobs:
        ids, panels, provisional, results, pilot = store_windows.measure(
            dest, tmp, device, rows, cfg, "epilogue", base)
    finalists = [r for r in rows if r["id"] in ("serial", provisional)]
    kernel_ids, kernel_panels, selected, kernel_results, kernel_pilot = store_windows.measure(
        dest, tmp, device, finalists, cfg, "kernel", base)
    return dict(schema="store-selection/2", parent=best["winner"], symbol=best["symbol"],
                timing_scope="after_last_wmma_to_vs", search=report, rows=rows,
                ids=ids, panels=panels, results=results, provisional=provisional,
                pilot=pilot, kernel_pilot=kernel_pilot,
                kernel_ids=kernel_ids, kernel_panels=kernel_panels, kernel_results=kernel_results,
                selected=selected, seconds=monotonic()-start)


def _verified(root, best, cfg, doc, raw):
    from .writeback import search
    base = _paths(root, best, "serial")
    source = base.with_suffix(".s").read_text()
    dest = root / "writeback"
    require(doc["symbol"] == best["symbol"] and doc["timing_scope"] == "after_last_wmma_to_vs",
            "store parent identity drift")
    jobs, report = search(source, reserved=("v0",), exclusive_output=True, waves=best["waves"])
    rows = doc["rows"]
    require(digest(report) == digest(doc["search"]) and len(rows) == 1 + len(jobs)
            and sha(dest / "preschedule.s") == report["preschedule_sha256"],
            "incomplete or changed store graph")
    for i, (text, proof) in enumerate([(source, None), *jobs]):
        row = rows[i]
        key = f"store{i}" if i else "serial"
        path = _paths(root, best, key)
        require(row["id"] == key and row["waves"] == best["waves"]
                and row["source_sha256"] == digest(text.encode()) == sha(path.with_suffix(".s"))
                and row["plain_sha256"] == sha(path.with_suffix(".co"))
                and digest(row["proof"]) == digest(proof)
                and row["core_sha256"] == rows[0]["core_sha256"], "store candidate drift")
        if raw:
            require(verify_binary(base.with_suffix(".co"), path.with_suffix(".co"), source)
                    == row["core_sha256"], "store prefix drift")
    provisional, results = "serial", []
    if jobs:
        provisional, results = store_windows.verify(
            dest, rows, doc["ids"], doc["panels"], doc["pilot"], cfg, "epilogue", base, raw)
    else:
        require(not doc["ids"] and not doc["panels"] and not doc["pilot"], "unexpected epilogue panel")
    require(provisional == doc["provisional"] and results == doc["results"],
            "store selection drift")
    finalists = [r for r in rows if r["id"] in ("serial", provisional)]
    selected, results = store_windows.verify(
        dest, finalists, doc["kernel_ids"], doc["kernel_panels"], doc["kernel_pilot"], cfg, "kernel", base, raw)
    require(selected == doc["selected"] and results == doc["kernel_results"],
            "kernel confirmation drift")
    return _paths(root, best, selected)


def delivery(root, best, cfg, *, raw=False):
    """Reconstruct the schedule and check its evidence before ATT and publication."""
    if not cfg.get("store_graph"):
        return _paths(root, best, "serial")
    from .writeback import replay, candidates
    doc = read(root / "writeback.json")
    rows = doc["rows"]
    require(doc["parent"] == best["winner"] and rows[0]["id"] == "serial",
            "wrong store parent")
    if doc.get("schema") == "store-selection/2":
        return _verified(root, best, cfg, doc, raw)
    require("schema" not in doc, "unknown writeback protocol")
    source = _paths(root, best, "serial").with_suffix(".s").read_text()
    jobs = candidates(source, reserved=("v0",), exclusive_output=True)
    require(digest([r["proof"] for r in rows]) == digest([None] + [p for _, p in jobs]),
            "incomplete or changed store graph")
    for i, row in enumerate(rows):
        require(row["id"] == (f"store{i}" if i else "serial"), "invalid store identity")
        path = _paths(root, best, row["id"])
        require(sha(path.with_suffix(".s")) == row["source_sha256"], "store source drift")
        if i:
            expected = replay(source, row["proof"], exclusive_output=True)
            require(expected == path.with_suffix(".s").read_text(), "store proof drift")
        if len(rows) > 1:
            require(sha(path.with_suffix(".co")) == row["plain_sha256"], "store CO drift")
    selected, reports = _selection(rows, doc["panels"], cfg)
    require(selected == doc["selected"] and reports == doc["results"], "store selection drift")
    if raw and doc["panels"]:
        from .diagnostics.online_report import replay_samples
        replay_samples(root, "writeback", doc["panels"], cfg, waves=best["waves"])
    return _paths(root, best, selected)
