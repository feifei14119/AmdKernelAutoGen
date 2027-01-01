"""Project frozen, verified measurements onto the two public pages."""

import json
import re
from pathlib import Path

from S6_bench.pytorch.comparison import comparison
from S6_bench.external.comparison import external
from S7_report.delivery import export_graph, export_baseline, export_winner


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _registers(assembly):
    """Read final code object metadata, including changes made during ISA search."""
    source = assembly.read_text(encoding="utf-8")
    counts = []
    for key in ("sgpr_count", "vgpr_count", "group_segment_fixed_size"):
        values = re.findall(rf"^\s*\.{key}:\s*(\d+)\b", source, re.MULTILINE)
        if len(values) != 1:
            raise ValueError(f"ambiguous {key} in {assembly}")
        counts.append(int(values[0]))
    return counts


def _candidate(base, dest, candidate, primary):
    symbol = candidate["symbol"]
    name = candidate["kernel_symbol"]
    if not all(re.fullmatch(r"[\w.-]+", s) and s not in {".", ".."} for s in (symbol, name)):
        raise ValueError("invalid report path")
    folder = base / "candidates" / symbol
    export_graph(base, dest, symbol, primary)
    ir, model = candidate["frozen_ir"], candidate["model"]
    compiled = _read(folder / "verification/flat.json")["compiled"]
    problem = candidate["problem"]
    distribution = model["resources"]["assigned_tgs_per_wgp"]
    return dict(
        symbol=symbol, kernel=name, rate=candidate["score_Tops"],
        problem=[problem[k] for k in "mnk"], layout=problem["layout"],
        dtype=problem["dtype"], wave=ir["wave_mn"], tg=ir["block_mnk"][:2],
        wave_grid=ir["wave_grid_mn"], waves=ir["waves_per_tg"],
        groups=sorted(set(distribution)), k=model["coreloop_k"], rounds=ir["rounds"],
        prefetch=ir["prefetch_tiles"], step=ir["tiles_per_round"],
        packed=ir.get("pre_shuffle", ""), panel=ir["block_mnk"][2],
        pair=ir.get("lds_pair_axis"), distance=ir.get("inst_prefetch_distance"),
        output_path="LDS 转排" if ir.get("writeback") else "直接写回",
        store_bits=8 * ir.get("writeback", {}).get("width_B", 4),
        pair_status=candidate.get("assessment", {}).get("wave_pair_lds"),
        staged=ir["staged"], depths=ir["fragment_depths"], buffers=ir["lds_slots"],
        estimates=[model["vgpr_est"], model["lds_bytes"]],
        compiled=[compiled[k] for k in ("sgpr_count", "vgpr_count", "group_segment_fixed_size")],
    )


def _dispatch(record, summary, model):
    """HIP events bracket the instrumented launch, unlike the in-kernel clock pair."""
    from statistics import median

    if record["winner"] != summary["winner"]:
        raise ValueError("final dispatch winner mismatch")
    index = record["ids"].index(record["winner"])
    times = [ns for panel in record["panels"] for sample in panel["samples"][index]
             for ns in sample.get("envelope_ns", [])]
    if not times:
        return None
    if min(times) <= 0:
        raise ValueError("invalid dispatch time")
    ns = median(times)
    return dict(ns=ns, rate=model["useful_ops"] / ns / 1000,
                bandwidth=model["logical_bytes"] / ns, peak_bw=model["dram_GBs"])


def collect(root, delivery, dest):
    """Collect verified evidence and export only the assets referenced by the pages."""
    root, delivery, dest = map(Path, (root, delivery, dest))
    dest.mkdir(parents=True, exist_ok=True)
    summary = _read(delivery / "summary.json")
    search = _read(root / "search/summary.json")
    manifest = _read(delivery / "manifest.json")
    wmma = _read(delivery / "wmma.json")
    if (manifest["batch"] != root.name or
            not search["winner"] == summary["winner"] == wmma["winner"]):
        raise ValueError("report inputs are from different deliveries")
    base = root / "baseline"
    plan = _read(base / "design/plan.json")
    queue = plan["validation_order"]
    candidates = {c["symbol"]: c for c in plan["candidates"]}
    if summary["symbol"] not in queue or candidates[summary["symbol"]]["kernel_symbol"] != summary["kernel"]:
        raise ValueError("winner missing from frozen design")
    rows = [_candidate(base, dest, candidates[s], queue[0]) for s in queue]
    band = search.get("clock_band")
    if band:
        from S5_isaOpt.workpoint import comparable_finals
        in_band = {r["symbol"] for r in comparable_finals(search["kernels"], band)}
    sources, durations = {}, None
    if (root / "search/checkpoint.json").is_file():
        from S4_preSchedule.stage import replay
        sources, durations = replay(root, queue)
    dispatch = None
    winner = candidates[summary["symbol"]]
    # Peak designs can use different M/N/K. The plan-level reference
    # describes its first design, which need not win hardware confirmation.
    model = winner.get("model_reference", plan["model_reference"])
    prescheduled = export_baseline(base, dest, winner, sources)
    for row in rows:
        if band:
            row["in_band"] = row["symbol"] in in_band
        evidence = root / "search" / (row["symbol"] + ".final.json")
        if evidence.exists():
            record = _read(evidence)
            if record["symbol"] != row["symbol"]:
                raise ValueError("mismatched final measurement")
            if row["symbol"] == summary["symbol"] and "panels" in record:
                dispatch = _dispatch(record, summary, model)
            row["measured"] = {key: record[key] for key in
                               ("cycles", "rate", "outer_ns", "eligible", "effective_mhz")}
    stores = root / "search/writeback.json"
    store_summary = None
    if (summary.get("writeback") != search.get("writeback")
            or ("writeback" in search and not stores.is_file())):
        raise ValueError("missing or inconsistent writeback summary")
    if stores.is_file():
        panel = _read(stores)
        if panel["parent"] != summary["winner"]:
            raise ValueError("writeback core identity mismatch")
        names = [r["id"] for r in panel["rows"]]
        selected = panel["selected"]
        if panel.get("schema") == "store-selection/2":
            from S5_isaOpt.stages import store_metrics
            store_summary = store_metrics(panel)
            if store_summary != search.get("writeback"):
                raise ValueError("writeback search summary drift")
            # The suffix panel contains two serial controls. Never index a
            # store arm into an independently ordered whole-kernel panel.
            if panel["kernel_panels"]:
                dispatch = _dispatch(dict(winner=selected, ids=panel["kernel_ids"],
                                          panels=panel["kernel_panels"]),
                                     dict(winner=selected), model)
            elif selected != "serial":
                raise ValueError("missing independent kernel confirmation")
        else:
            if "writeback" in search:
                raise ValueError("writeback protocol mismatch")
            store_summary = dict(tested=len(names) - 1, seconds=panel["seconds"],
                                 changed=selected != "serial")
            if panel["panels"]:
                dispatch = _dispatch(dict(winner=selected, ids=names, panels=panel["panels"]),
                                     dict(winner=selected), model)
    intervals = delivery / "intervals.json"
    if intervals.exists():
        rows_by_id = {r["symbol"]: r for r in _read(intervals)["rows"]}
        for c in rows:
            if rows_by_id[c["symbol"]]["winner"] != next(
                r["winner"] for r in search["kernels"] if r["symbol"] == c["symbol"]
            ):
                raise ValueError("interval winner drift")
    relative, host = export_winner(root, delivery, dest, winner)
    profile = plan["profile"]
    data = dict(
        external=external(root, delivery, winner, model, plan["output_type"]),
        comparison=comparison(root, delivery, winner, model, plan["output_type"]),
        dispatch=dispatch, writeback=store_summary, host=host, prescheduled=prescheduled,
        assembly=relative.as_posix(), bundle=relative.parent.as_posix() + "/",
        batch=root.name, card=profile["card"], peak=model["compute_Tops"],
        wgp=profile["wgp"], clock=profile["clock_MHz"], output=plan["output_type"],
        limits=[profile[k] for k in ("normal_sgpr_per_wave", "vgpr_limit", "lds_per_block")],
        search_seconds=durations["search"] if durations else None,
        candidates=rows, tested=search["tested"], band=bool(band),
        winner={key: summary.get(key) for key in
                ("symbol", "stage", "cycles", "rate", "design_percent")},
        registers=_registers(dest / relative), pct=wmma["overall"]["percent"],
        ideal=wmma["ideal_sclk"],
    )
    return data, dest / relative, summary["kernel"]
