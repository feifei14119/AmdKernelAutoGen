"""Hardware coverage of instruction movements, from frozen round evidence."""

from collections import Counter
from pathlib import Path
import json
from asm_opt.core import require
from asm_opt.frontend import parse


def replay(order, edits):
    """Independent reconstruction for the numeric actions emitted by positions."""
    seq = list(order)
    for e in edits:
        if e["op"] == "insert":
            seq.remove(e["source"])
            seq.insert(e["position"], e["source"])
        elif e["op"] == "swap":
            a, b = seq.index(e["source"]), seq.index(e["target"])
            seq[a], seq[b] = seq[b], seq[a]
        else:
            require(e["op"] == "layout", "unknown positional action")
            for slot, items in e["slots"].items():
                anchor = e["anchors"][int(slot)]
                for i in items:
                    seq.remove(i)
                    seq.insert(seq.index(anchor) + 1, i)
                    anchor = i
    return seq


def summary(root, rounds):
    from S5_isaOpt.online import advances
    from asm_opt.core import read

    cfg = read(root / "checkpoint.json")["context"]["config"]
    programs = {}
    reports = []
    previous = {}
    for rec in rounds:
        s = rec["symbol"]
        if s not in programs:
            p = parse((root / s / (rec["base"]["id"] + ".s")).read_text())
            programs[s] = [x.text for x in p.code]
        rows = {x["id"]: x for x in rec["rows"]}
        previous[rec["base"]["id"]] = rec["base"]["order"]
        counts = Counter()
        seen = set()
        parents = []
        for branch in rec["stats"].get("positions", []):
            parent = previous[branch["parent"]]
            sites = {x["source"]: x for x in branch["positions"]}
            possible = 0
            for x in sites.values():
                require(parent[x["position"]] == x["source"], "position parent drift")
                possible += sum(b - a + 1 for a, b in x["allowed"]) - 1
            counts["possible"] += possible
            trials = []
            for attempt in branch["attempts"]:
                item = dict(attempt)
                if item["kind"] == "insert":
                    e = item["edits"][0]
                    require(
                        any(
                            a <= e["position"] <= b
                            for a, b in sites[e["source"]]["allowed"]
                        ),
                        "insert outside domain",
                    )
                    counts["proposed"] += 1
                # Older evidence left continued edits picked by a control lane
                # at budget. Reconcile only with a matching measured row and
                # subject it to all parent, edit and replay checks below.
                candidate = rows.get(item.get("id"))
                if (item["status"] == "budget" and candidate is not None
                        and candidate["origin"] in ("depctr", "release")
                        and candidate["action"].get("continued_control")):
                    item.update(status="measured", origin=candidate["origin"],
                                recorded_status="budget")
                if item["status"] == "measured":
                    row = rows[item["id"]]
                    require(
                        item["id"] not in seen
                        and row["parent"] == branch["parent"]
                        and row["action"]["edits"] == item["edits"]
                        and replay(parent, item["edits"]) == row["order"],
                        "edit replay drift",
                    )
                    seen.add(item["id"])
                    counts[item["kind"]] += 1
                    item.update(
                        {
                            k: row[k]
                            for k in ("cycles", "rate", "confirmed", "origin", "gain")
                        }
                    )
                trials.append(item)
            parents.append(dict(branch, attempts=trials))
        require(
            seen == {x["id"] for x in rows.values() if "edits" in x["action"]},
            "missing edit trace",
        )
        if "parent_epsilon" in cfg:
            for x, d, advanced in advances(
                list(rows.values()), rec["incumbent_confirm"], cfg["parent_epsilon"]
            ):
                require(
                    x["advance"] == advanced and x["increment"] == d,
                    "parent update drift",
                )
        previous.update({i: x["order"] for i, x in rows.items()})
        reports.append(
            dict(
                symbol=s,
                round=rec["round"],
                counts=dict(counts),
                parents=parents,
                target=rec["stats"].get("position_target", 0),
                measured=len(seen),
                reserved=sum(x["origin"] == "position" for x in rows.values()),
                advances=[x["id"] for x in rows.values() if x.get("advance")],
            )
        )
    return dict(schema="instruction-positions/1", rounds=reports, code=programs)


def markdown(data):
    lines = [
        "",
        "## 逐指令位置搜索",
        "",
        "每轮按父版本分别统计。位置数是硬依赖域中的非原位单移位置，尚需完整证明。提案含重复。预留实测是通过独立名额上机的数量，其他名额也能选到逐指令候选。",
        "",
        "|设计|轮|父版本|位置数|单移提案|预留目标|预留实测|单移实测|交换|双移|窗口|间隙布局|合计实测|",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in data["rounds"]:
        c = Counter(r["counts"])
        lines.append(
            "|"
            + "|".join(
                map(
                    str,
                    [
                        r["symbol"],
                        r["round"],
                        len(r["parents"]),
                        c["possible"],
                        c["proposed"],
                        r["target"],
                        r["reserved"],
                        c["insert"],
                        c["swap"],
                        c["pair"],
                        c["window"],
                        c["layout"],
                        r["measured"],
                    ],
                )
            )
            + "|"
        )
    return lines + ["", "[逐指令位置浏览](positions.html) · [位置明细](positions.json)"]


def page(data):
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    return (
        Path(__file__)
        .with_name("positions.html")
        .read_text()
        .replace("<!--RECORDS-->", raw)
    )
