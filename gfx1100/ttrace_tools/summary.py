"""Aggregate rocprofv3 dispatches in raw ATT ticks."""
import json
from collections import Counter


def parse_att_directory(dest):
    sites = {}
    stalls = Counter()
    counts = Counter()
    waves = 0
    wave_cycles = 0
    ui_dirs = []
    for listing in sorted(dest.rglob("code.json")):
        ui_dirs.append(str(listing.parent))
        code = {r[2]: r[0] for r in json.loads(listing.read_text())["code"]}
        lines = list(code)
        neighbors = {line: [code[k] for k in lines[max(0, i - 2) : i + 3]] for i, line in enumerate(lines)}
        for filename in sorted(listing.parent.glob("se*_wv*.json")):
            record = json.loads(filename.read_text())
            if not record.get("num_insts") or record.get("num_stitched") != record["num_insts"]:
                continue
            wave = record["wave"]
            for _, _, stall, _, line in wave["instructions"]:
                instr = code.get(line, "unknown").split() or ["unknown"]
                op = " ".join(instr) if instr[0].startswith("s_waitcnt") else instr[0]
                stalls[op] += stall
                counts[op] += 1
                if op.startswith("s_waitcnt"):
                    site = sites.setdefault(
                        (str(listing.parent), line),
                        dict(
                            ui=str(listing.parent),
                            line=line,
                            instruction=op,
                            context=neighbors[line],
                            count=0,
                            stall_cycles=0,
                        ),
                    )
                    site["count"] += 1
                    site["stall_cycles"] += stall
            wave_cycles += wave["end"] - wave["begin"]
            waves += 1
    if not waves:
        raise ValueError(
            "目标 CU / SIMD 没有完整解码的 wave，请检查 rocprof.log 或调整 --target-cu / --simd-select / --se-mask"
        )
    return {
        "directory": str(dest),
        "rocprof_log": str(dest / "rocprof.log"),
        "ui_dirs": ui_dirs,
        "complete_waves": waves,
        "wait_sites": sorted(sites.values(), key=lambda x: -x["stall_cycles"]),
        "time_unit": "ATT tick",  # legacy *_cycles fields are decoder values
        "wave_cycles": wave_cycles,
        "mean_wave_cycles": wave_cycles / waves,
        "stall_cycles_by_instruction": dict(stalls.most_common()),
        "instruction_counts": dict(counts.most_common()),
    }
