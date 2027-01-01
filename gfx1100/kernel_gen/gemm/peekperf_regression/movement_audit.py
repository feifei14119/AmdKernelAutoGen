"""Compare verified position evidence after publication. No search imports this module."""

from collections import Counter
from asm_opt.core import digest, read, require, sha


def summarize(data):
    """Use the original parent only. Feedback changes subsequent branches."""
    starts = {}
    measured = Counter()
    for r in data["rounds"]:
        measured[r["symbol"]] += r["measured"]
        if r["round"] or not r["parents"]:
            continue
        s = r["symbol"]
        require(s not in starts, "duplicate first pass")
        source = digest(data["code"][s])
        moves = set()
        for x in r["parents"][0]["positions"]:
            i = x["source"]
            require(i == x["position"], "expected original baseline")
            for lo, hi in x["allowed"]:
                require(0 <= lo <= hi < len(data["code"][s]), "invalid insertion interval")
                moves.update((i, j) for j in range(lo, hi+1) if i != j)
        starts[s] = (source, moves)
    return starts, measured


def compare(old, new):
    before, a = summarize(old)
    after, b = summarize(new)
    same = {s for s in before.keys() & after.keys() if before[s][0] == after[s][0]}
    return dict(
        matched=len(same), old=len(before), new=len(after),
        missing=sorted(before.keys() - same), added=sorted(after.keys() - same),
        before=sum(len(before[s][1]) for s in same),
        after=sum(len(after[s][1]) for s in same),
        lost={s:len(delta) for s in sorted(same) if (delta := before[s][1] - after[s][1])},
        gained={s:len(delta) for s in sorted(same) if (delta := after[s][1] - before[s][1])},
        old_measured=sum(a.values()), new_measured=sum(b.values()),
    )


def positions(run, record):
    manifest = run / "audit/manifest.json"
    path = run / "audit/positions.json"
    if not manifest.is_file() or not path.is_file():
        return None
    require(sha(manifest) == record["audit"] and sha(path) == read(manifest)["files"]["positions.json"],
            "position evidence drift")
    return read(path)


def report(run, row, previous):
    from .records import comparable
    peers = [x for x in previous if x["batch"] != row["batch"] and comparable(row, x)]
    if not peers or not row["cold"]:
        return ""
    best = max(peers, key=lambda x:x["metric"]["rate"])
    require(best["batch"].isdecimal(), "bad comparison batch")
    heading = "\n## 首轮指令移动覆盖 · 对照 " + best["batch"] + "\n\n"
    from .records import previous_positions
    from pathlib import Path
    old = previous_positions(Path(__file__).resolve().parent, best)
    new = positions(run, row)
    if not old or not new:
        return heading + "缺少完整位置证据，无法比较。\n"
    stats = compare(old, new)
    return heading + (
        f"相同基准 {stats['matched']} 项，原有 {stats['old']} 项，本次 {stats['new']} 项。"
        f"相同基准的单指令插入位置从 {stats['before']} 到 {stats['after']}，"
        f"消失 {sum(stats['lost'].values())}，新增 {sum(stats['gained'].values())}。"
        f"全轮位置类实测从 {stats['old_measured']} 到 {stats['new_measured']}。\n\n"
        f"缺少相同基准的原项 {stats['missing']}。位置减少项 {stats['lost']}。\n\n"
        "仅比较相同 ISA 的首轮硬依赖允许位置，计数器、实际编码和完整证明可能继续拒绝候选。"
        "后续反馈父项和实测覆盖随搜索过程变化。\n")
