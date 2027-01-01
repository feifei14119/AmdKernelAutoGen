"""Derive ATT observations from verified isa_opt diagnostics without changing receipts."""

import json
from collections import defaultdict
from statistics import median


def uncovered(spans, begin, end):
    """Measure the complement of the union, including events crossing the left edge."""
    cursor = begin
    missing = 0
    for start, stop in spans:
        if start >= end:
            break
        missing += max(0, start - cursor)
        cursor = max(cursor, stop)
    return missing + max(0, end - cursor)


def summarize(trace):
    """Keep the exact wave and WMMA-to-WMMA windows used by the plugin.

    A positive gap after one event need not be unoccupied on the wave, much
    less on the GPU. The pair statistics and window union are independent.
    """
    if trace["unit"] != "ATT ticks" or len(trace["waves"]) != trace["complete"]:
        raise ValueError("invalid ATT unit or wave count")
    samples = {(s["wave"], s["q"]): s["interval"] for s in trace["samples"]}
    if not samples or len(samples) != len(trace["samples"]):
        raise ValueError("empty or duplicate ATT windows")
    groups = defaultdict(list)
    gaps = []
    early = defaultdict(list)

    def vm_stall(groups):
        return sum(
            stall for group in groups for _, _, stall, _, text in group["events"] if "vmcnt" in text
        )

    for wave in trace["waves"]:
        events, anchors = [], []
        early["prologue"].append(vm_stall(wave.get("prologue", [])))
        for q, tile in enumerate(wave["tiles"]):
            if q < 4:
                early[f"q{q}"].append(vm_stall(tile))
            anchor = None
            for group in tile:
                for _, issue, stall, duration, text in group["events"]:
                    if anchor is None and text.startswith("v_wmma_"):
                        anchor = len(events)
                    events.append((issue, stall, duration, text, group["tag"]))
            if anchor is None:
                raise ValueError("missing WMMA anchor")
            anchors.append(anchor)
        spans = sorted((i - s, i - s + d) for i, s, d, _, _ in events)
        for q, (a, b) in enumerate(zip(anchors, anchors[1:])):
            key = (wave["wave"], q)
            if key not in samples:
                continue
            begin, end = events[a][0], events[b][0]
            if end <= begin or end - begin != samples[key]:
                raise ValueError("ATT anchor mismatch")
            gaps.append(uncovered(spans, begin, end))
            for j in range(a, b):
                i, stall, duration, text, role = events[j]
                nxt, next_stall, _, after, _ = events[j + 1]
                before = text if text.startswith("s_waitcnt") else text.split()[0]
                gap = max(0, (nxt - next_stall) - (i - stall + duration))
                group = wave["high_wave"], role, before, after.split()[0]
                groups[group].append((stall, nxt - i, gap))
    if len(gaps) != len(samples):
        raise ValueError("unmatched ATT windows")
    rows = []
    for (path, role, before, after), values in sorted(groups.items()):
        stalls, deltas, uncovered_pairs = zip(*values)
        rows.append(
            dict(
                path=path,
                role=role,
                before=before,
                after=after,
                observations=len(values),
                stall=median(stalls),
                issue_delta=median(deltas),
                gap=median(uncovered_pairs),
                max_gap=max(uncovered_pairs),
            )
        )
    rows.sort(key=lambda r: (-r["gap"], -r["max_gap"]))
    return dict(
        unit=trace["unit"],
        windows=len(gaps),
        median_interval=median(samples.values()),
        median_uncovered=median(gaps),
        early_vm={k: median(v) for k, v in early.items()},
        transitions=rows,
    )


def analyze(symbol_folder, tested):
    """The L2 trace belongs to the tested variant, even on fallback."""
    folders = dict(asm="baseline", l1="baseline" if not (symbol_folder / "l1").exists() else "l1", l2="candidates/" + tested)
    return {
        tag: summarize(json.loads((symbol_folder / path / "diagnostics.json").read_text()))
        for tag, path in folders.items()
    }
