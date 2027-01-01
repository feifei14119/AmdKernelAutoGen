"""Diagnostic queue hypothesis. Never used for scheduling, legality or ranking."""
import json
from pathlib import Path
import re

PROFILE = Path(__file__).resolve().parents[3]/"hw_prob/gpu_sim_prob/regression/att_queue/profile.json"


def estimate(table, rows, axis):
    """Only use layouts with equal one- and four-chain timings in the measured grid."""
    if not PROFILE.exists() or axis.get("model") != "gfx11-padded-block-v1":
        return None
    profile = json.loads(PROFILE.read_text())
    if table[0][1].strip() != "s_setreg_imm32_b32 hwreg(26, 0, 2), 2":
        return None
    grid = {(r["chains"], r["b"], r["c"]): (r["first"], r["stride"])
            for r in profile["grid"] if r["mode"] == 2}
    events, checks = [], []
    layout = None
    free = 0
    for j, (row, (attempt, issue)) in enumerate(zip(rows,axis["estimated_rows"],strict=True)):
        line, text = table[row[-1]-1]
        text = text.strip()
        op = text.split()[0]
        if op == profile["isa"]:
            regs = [(int(lo),int(hi)) for lo,hi in re.findall(r"v\[(\d+):(\d+)\]",text)]
            if len(regs)!=4 or regs[0]!=regs[3] or any(hi-lo!=7 for lo,hi in regs):
                return None
            c,a,b = [lo for lo,_ in regs[:3]]
            if min(abs(c-a),abs(c-b),abs(a-b)) < 8:
                return None
            key = ((b-a)%4,(c-a)%4)
            if layout is not None and layout != key:
                return None
            layout = key
            pair = grid.get((1,*key))
            if not pair or pair != grid.get((4,*key)):
                return None
            latency, stride = pair
            start = max(issue, free)
            free = start + stride
            events.append(dict(index=j,line=line,issue=issue,start=start,end=free,
                               release=start+latency))
        elif op == "s_waitcnt_depctr":
            match = re.fullmatch(r"s_waitcnt_depctr\s+depctr_va_vdst\((\d+)\)",text)
            if not match:
                return None
            n = int(match[1])
            if n < min(15,len(events)):
                predicted = max(attempt,events[-1-n]["release"])
                checks.append(dict(index=j,line=line,predicted=predicted,observed=issue,
                                   error=predicted-issue))
        elif not op.startswith(("s_", "ds_", "global_")) or op.startswith("s_setreg"):
            return None
    if not checks or not events:
        return None
    # A late threshold observation can mask an earlier release. Count informative checks separately.
    active = sum(x["predicted"] > axis["estimated_rows"][x["index"]][0]+2 for x in checks)
    worst = max(abs(x["error"]) for x in checks)
    return dict(model="single-wave-fifo/1", unit="estimated SCLK", layout=layout,
                first=latency, stride=stride, events=events, checks=checks,
                informative=active, max_error=worst, display=active>=2 and worst<=2)


def coverage(events, begin, end):
    """Include work queued in the previous period. Intervals are disjoint by construction."""
    return sum(max(0,min(end,e["end"])-max(begin,e["start"])) for e in events)
