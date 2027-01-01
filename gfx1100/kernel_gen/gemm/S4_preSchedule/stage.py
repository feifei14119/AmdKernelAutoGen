"""A separate online stage using the shared GPU budget and resume ledger."""
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

from asm_opt import online
from asm_opt.core import read, require, save, sha
from asm_opt.preschedule import warm_start
from . import source_hash


def run(cfg, keys, records, elapsed, evaluate, checkpoint, ready, out, ahead, context):
    from S5_isaOpt import prefetch

    def measure(task):
        symbol, history, rnd, n, fast = task
        print("preschedule", symbol, "budget", n, flush=True)
        ahead.fill(records, symbol)
        sp, ctx = ready(symbol)
        prepared, status = None, "serial"
        if ahead.limit:
            prepared, status = ahead.take(sp, n, fast)
            ahead.fill(records, symbol)
        if prepared is None:
            rows, stats = warm_start.prepare(sp, n, fast)
            prepared = (rows, stats, stats["seconds"])
        result = evaluate(sp, history, n, rnd, fast, ctx, prepared)
        if cfg.get("trace_policy"):
            result["stats"]["trace_deferred"] = True
        if cfg.get("prefetch_workers"):
            result["stats"]["prefetch"] = dict(
                status=status, ticket=prefetch.task_key(context, task), effort=prepared[2] if status == "hit" else 0)
        return result

    if not cfg.get("periodic_seeds"):
        return
    previous = len(records)
    while len(records) < len(keys):
        task, _ = online.schedule(cfg, keys, records, elapsed())
        if task is None:
            break
        require(task[2] == 0, "unexpected ISA task in preschedule")
        online.execute_task(task, records, measure, checkpoint)
        if records[-1]["rows"]:
            export(records[-1], out / "preschedule" / task[0], lambda: ready(task[0])[0])
    ahead.close()
    # A restart may have committed the last measurement before publishing its source.
    warm_start.review(records, cfg)
    for rec in records[:previous]:
        if rec["round"] == 0 and rec["rows"]:
            dest = out / "preschedule" / rec["symbol"]
            export(rec, dest, lambda: ready(rec["symbol"])[0])


def best(rec):
    require(rec["round"] == 0 and "periodic" in rec["stats"], "not a preschedule receipt")
    row = min(rec["rows"], key=lambda x: x["cycles"])
    require(row["confirmed"] and row["origin"] == "periodic"
            and row["cycles"] == online.cycles(row["confirm"]), "invalid preschedule winner")
    return row


def export(rec, dest, space, archived=None):
    row = best(rec)
    evidence = dict(symbol=rec["symbol"], flat_sha256=rec["base"]["source_sha256"],
                    id=row["id"], source_sha256=row["source_sha256"], cycles=row["cycles"])
    target = dest / "prescheduled.s"
    if archived is not None:
        require(sha(archived) == row["source_sha256"], "preschedule archive drift")
    if not dest.exists() and archived is None:
        sp = space()
        require(sp.symbol == rec["symbol"] and source_hash(sp.program.source) == evidence["flat_sha256"],
                "preschedule input drift")
        child, _ = sp.prove(row)
        require(source_hash(child.source) == row["source_sha256"], "preschedule replay drift")
    if not dest.exists():
        source = archived.read_text() if archived is not None else child.source
        dest.parent.mkdir(exist_ok=True, parents=True)
        with TemporaryDirectory(dir=dest.parent) as tmp:
            folder = Path(tmp) / "source"
            folder.mkdir()
            (folder / target.name).write_text(source)
            save(folder / "receipt.json", evidence)
            folder.rename(dest)
    require(read(dest / "receipt.json") == evidence and sha(target) == row["source_sha256"],
            "preschedule artifact drift")
    return target


def timing(rounds):
    result = dict(preschedule=0., search=0.)
    for rec in rounds:
        seconds = rec.get("stage_seconds", rec["elapsed"])
        require(isfinite(seconds) and seconds >= 0, "invalid stage duration")
        result["preschedule" if "periodic" in rec["stats"] else "search"] += seconds
    return result


def replay(root, queue):
    """Rebuild missing stage sources for previously frozen Online deliveries."""
    from asm_opt_plugin.online_space import Space
    from gpu_sim.profile import load

    base, search = root / "baseline", root / "search"
    plan = base / "design/plan.json"
    job = read(search / "checkpoint.json")
    require(sha(plan) == job["context"]["plan"], "preschedule plan drift")
    cfg = job["context"]["config"]
    rounds = []
    for key, expected in sorted(job["steps"].items()):
        if key.startswith("round-"):
            require(Path(key).name == key and sha(search / key) == expected, "round evidence drift")
            rounds.append(read(search / key))
    summary = read(search / "summary.json")
    require(warm_start.review(rounds, cfg) == summary.get("periodic", []), "preschedule review drift")
    files = {}
    for rec in rounds:
        if "periodic" not in rec["stats"] or not rec["rows"]:
            continue
        symbol = rec["symbol"]
        require(symbol in queue and Path(symbol).name == symbol and symbol not in (".", ".."),
                "unexpected stage symbol")
        dest = Path(__file__).resolve().parent / "out" / root.name / symbol
        archived = search / "preschedule" / symbol / "prescheduled.s"
        files[symbol] = export(rec, dest, lambda: Space(
            plan, read(plan), base / "candidates" / symbol, symbol, load(), cfg), archived if "stage_seconds" in summary else None)
    if cfg.get("store_protocol"):
        from S5_isaOpt import stages
        for name in (stages.FREEZE, stages.WRITEBACK):
            require(sha(search / name) == job["steps"].get(name), "writeback stage receipt drift")
        frozen = read(search / stages.FREEZE)
        panel = read(search / stages.WRITEBACK)
        require(frozen["symbol"] in queue and frozen["winner"] == panel["parent"] == summary["winner"]
                and panel["freeze_sha256"] == job["steps"][stages.FREEZE],
                "writeback stage input drift")
        if expected := panel["search"]["preschedule_sha256"]:
            export_store(search / "writeback/preschedule.s", expected,
                         Path(__file__).resolve().parent / "out" / root.name / frozen["symbol"])
    return files, timing(rounds)


def export_store(source, expected, dest):
    """Keep the second preschedule separate from the original Flat-to-core output."""
    from asm_opt.core import digest
    payload = source.read_bytes()
    require(digest(payload) == expected, "writeback preschedule source drift")
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / "writeback.s"
    if not target.exists():
        with TemporaryDirectory(dir=dest) as tmp:
            path = Path(tmp) / target.name
            path.write_bytes(payload)
            path.rename(target)
    require(sha(target) == expected, "writeback preschedule export drift")
    return target
