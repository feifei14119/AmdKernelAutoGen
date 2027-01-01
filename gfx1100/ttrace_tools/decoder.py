"""Import a single rocprofv3 ATT dispatch. No hardware calls."""

from collections import Counter, defaultdict
from statistics import median

import hashlib
import json
from pathlib import Path


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def canonical(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )


def digest(value):
    data = value if isinstance(value, bytes) else canonical(value).encode()
    return hashlib.sha256(data).hexdigest()


def sha(path):
    return digest(Path(path).read_bytes())


def read(path):
    def fail(token):
        raise ValueError(f"non-finite value: {token}")

    return json.loads(Path(path).read_text(), parse_constant=fail)


def decode(directory, pcs=None, symbol=None):
    paths = list(directory.rglob("code.json"))
    require(len(paths) == 1, "expected one ATT dispatch")
    ui = paths[0].parent
    rows = read(paths[0])["code"]
    table, rejected, waves = {}, Counter(), []
    stalls = defaultdict(list)
    if symbol:
        require(any(r[0].strip() == "; " + symbol for r in rows), "ATT symbol mismatch")
    for r in rows:
        if r[0].startswith(";"):
            continue
        require(r[2] not in table, "duplicate ATT line")
        table[r[2]] = (r[0], r[5])
    lookup = {x["pc"]: x for x in pcs} if pcs else {}
    for path in sorted(ui.glob("se*_wv*.json")):
        data = read(path)
        arr = data["wave"]["instructions"]
        if not arr or data["num_insts"] != data["num_stitched"] or data["num_insts"] != len(arr):
            rejected["partial_or_empty"] += 1
            continue
        events = []
        for t, category, stall, duration, line in arr:
            if line not in table:
                rejected["missing_line"] += 1
                break
            text, pc = table[line]
            if pcs is not None and (
                pc not in lookup or text.split()[0] != lookup[pc]["asm"].split()[0]
            ):
                rejected["unmapped_pc"] += 1
                break
            if min(t, stall, duration) < 0 or events and t + stall < events[-1]["issue"]:
                rejected["bad_time"] += 1
                break
            events.append(
                {
                    "issue": t + stall,
                    "stall": stall,
                    "duration": duration,
                    "pc": pc,
                    "id": lookup.get(pc, {}).get("id"),
                    "text": text,
                }
            )
        else:
            waves.append({"wave": path.name, "sha256": sha(path), "events": events})
            for e in events:
                stalls[e["pc"]].append(e["stall"])
    return {
        "unit": "ATT ticks",
        "dispatch": ui.name,
        "code_sha256": sha(paths[0]),
        "complete": len(waves),
        "rejected": dict(rejected),
        "waves": waves,
        "sites": [{"pc": k, "count": len(v), "median_stall": median(v)} for k, v in stalls.items()],
    }


def bindings(original, child, order):
    """Relocate by proven order only for identical code, otherwise unique bytes.

    Repeated encodings without a verified bijection stay unmapped. Never
    transfer a PC or assign inserted control instructions an old identity.
    """
    base = [x["encoding"] for x in original]
    enc = [x["encoding"] for x in child]
    require(sorted(order) == list(range(len(base))), "invalid instruction permutation")
    if [base[i] for i in order] == enc:
        return list(order)
    count = Counter(base)
    new = Counter(enc)
    unique = {x: i for i, x in enumerate(base) if count[x] == new[x] == 1}
    return [unique.get(x) for x in enc]


def observations(decoded, ids, window, co, source):
    """Fold each complete wave separately to avoid favoring long traces."""
    begin, end = window
    require(0 <= begin < end <= len(ids) and decoded["unit"] == "ATT ticks",
            "invalid ATT window")
    sites = defaultdict(list)
    waves = []
    for wave in decoded["waves"]:
        events = wave["events"]
        require(all(type(x["id"]) is int and 0 <= x["id"] < len(ids)
                    and x["stall"] >= 0 for x in events), "unbound trace event")
        events = [x for x in events if begin <= x["id"] < end]
        if not events:
            continue
        wave_sites = defaultdict(list)
        for event in events:
            key = ids[event["id"]]
            if key is not None:
                wave_sites[key].append(event["stall"])
        waves.append(wave["sha256"])
        for key, stalls in wave_sites.items():
            sites[key].append((sum(stalls), len(stalls)))
    points = []
    for key, values in sorted(sites.items()):
        ticks = [v[0] for v in values]
        center = median(ticks)
        if not center:
            continue
        confidence = sum(t > 0 for t in ticks) / len(waves)
        points.append(dict(id=key, ticks=center, confidence=confidence,
                           hits=sum(v[1] for v in values), waves=len(values)))
    return dict(schema="att-feedback/1", unit="ATT ticks", co=co, source=source,
                window=list(window), mapping=digest(ids), mapped=sum(i is not None for i in ids),
                waves=waves, sites=points, code=decoded["code_sha256"],
                rejected=decoded["rejected"])
