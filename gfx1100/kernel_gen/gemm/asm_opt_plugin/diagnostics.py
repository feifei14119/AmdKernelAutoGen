"""Join dynamic ISA to stable macro instances and recover logical iteration IDs."""

from collections import Counter, defaultdict, deque
from statistics import median

from asm_opt.core import require


def trace_tiles(m, events, replayed):
    """Join issued IDs to logical tiles, including residue steps and peeled WMMA."""
    tiles = replayed["tiles"]
    refs = defaultdict(deque)
    for item in replayed["bindings"]:
        for i in item["ids"]:
            refs[i].append(item["ref"])
    first = {gs[0].ids[0] for gs in m.by_step.values()}
    first.update(gs[0].ids[0] for gs in m.by_remainder.values())
    q = -1
    peeled = False
    for e in events:
        i = e["id"]
        x = m.meta[m.roles[i]]
        phase = x["phase"]
        if phase == "setup" or (phase == "remainder" and x["step"] is None):
            continue
        if i in first:
            q += 1
        if x["step"] is not None:
            require(0 <= q < tiles and q % m.period == x["step"], "unroll trace mismatch")
        band = {"prologue": -1, "epilogue": tiles}.get(phase, q)
        if m.clamped and phase == "epilogue" and x["tag"] in ("acc", "read_A", "read_B"):
            if not peeled:
                peeled = True
                q += 1
            require(q == tiles - 1, "incorrect peeled tile")
            band = q
        ref = refs[i].popleft() if refs[i] else None
        node = x.get("node")
        if ref and 0 <= band < tiles and x["tag"] in ("acc", "read_A", "read_B"):
            relative = (ref[0], ref[1] - band, ref[2])
            require(node is None or node == relative, "event outside its tile")
            node = relative
        yield e, band, ref, node
    require(q == tiles - 1 and not any(refs.values()), "missing dynamic iteration")


def diagnose(m, trace):
    from asm_opt_plugin.semantics import replay

    require(trace["unit"] == "ATT ticks", "unknown trace unit")
    tiles = m.base.pipe["tiles"]
    summaries = []
    samples = []
    sites = defaultdict(list)
    paths = [
        replay(m, tiles, high, range(len(m.p.code))) for high in range(2 if m.slices == 1 else 1)
    ]
    for wave in trace["waves"]:
        traffic = Counter(
            e["id"]
            for e in wave["events"]
            if m.meta[m.roles[e["id"]]]["tag"] not in ("wait", "control/address")
        )
        valid = [
            p
            for p in paths
            if Counter(i for binding in p["bindings"] for i in binding["ids"]) == traffic
        ]
        require(len(valid) == 1, "trace path differs from loop replay")
        intervals = defaultdict(list)
        bands = defaultdict(list)
        for e, band, ref, node in trace_tiles(m, wave["events"], valid[0]):
            i = e["id"]
            name = m.roles[i]
            x = m.meta[name]
            if 0 <= band < tiles:
                intervals[band].append(e)
            tag = x["tag"]
            if tag == "wait":
                sites[(i, x["purpose"])].append(e["stall"])
            if tag == "control/address":
                continue
            if not bands[band] or bands[band][-1]["group"] != name:
                bands[band].append(
                    dict(
                        group=name,
                        ref=ref,
                        tag=x.get("purpose", tag),
                        node=node,
                        start=e["issue"] - e["stall"],
                        end=e["issue"],
                        stall=0,
                        ids=[],
                        events=[],
                    )
                )
            part = bands[band][-1]
            part["end"] = max(part["end"], e["issue"] + max(1, e["duration"] - e["stall"]))
            part["stall"] += e["stall"]
            part["ids"].append(i)
            part["events"].append([i, e["issue"], e["stall"], e["duration"]])
        anchors = []
        for k in range(tiles):
            w = [e for e in intervals[k] if m.p.code[e["id"]].kind == "wmma"]
            require(len(w) == 9 * m.slices, "incomplete accumulation")
            anchors.append(w[0]["issue"])
            # Verify observed logical data movement and the numerical K order.
            ops = [tuple(g["node"]) for g in bands[k] if g["node"]]
            require(
                [g["node"][2] for g in bands[k] if g["tag"] == "acc" for _ in g["ids"]]
                == [i // 9 for i in range(9 * m.slices)],
                "K accumulation order",
            )
            for side in "AB":
                require(
                    ops.count(("read_" + side, 1, 0)) == int(k + 1 < tiles), "tail read mismatch"
                )
        for k in range(4, tiles - 5):
            events = intervals[k]
            waits = [x for x in events if x["text"].startswith("s_waitcnt")]
            row = dict(
                tile=k,
                interval=anchors[k + 1] - anchors[k],
                lgkm=sum(x["stall"] for x in waits if "lgkmcnt" in x["text"]),
                vm=sum(x["stall"] for x in waits if "vmcnt" in x["text"]),
            )
            reads = [
                g
                for g in bands[k]
                if g["node"] and g["node"][0].startswith("read_") and g["node"][1] == 1
            ]
            last = max(e["issue"] for e in events if m.p.code[e["id"]].kind == "wmma")
            row["next_read_minus_last_wmma"] = (
                min(e["issue"] for e in events if e["id"] in {i for g in reads for i in g["ids"]})
                - last
            )
            row["entry_wait"] = events[0]["stall"]
            span = [e for e in wave["events"] if anchors[k] <= e["issue"] < anchors[k + 1]]
            for counter in ("lgkm", "vm"):
                row["anchor_" + counter] = sum(
                    x["stall"] for x in span if counter + "cnt" in x["text"]
                )
            row["wave"] = wave["wave"]
            samples.append(row)
        summaries.append(
            dict(
                wave=wave["wave"],
                high_wave=valid[0]["high_wave"],
                prologue=bands[-1],
                epilogue=bands[tiles],
                tiles=[bands[i] for i in range(tiles)],
            )
        )
    require(samples, "no steady-state sample")
    return dict(
        complete=len(summaries),
        waves=summaries,
        unit="ATT ticks",
        samples=samples,
        median={k: median(x[k] for x in samples) for k in samples[0] if k not in ("tile", "wave")},
        sites=[
            dict(id=i, role=role, median=median(v), count=len(v)) for (i, role), v in sites.items()
        ],
    )


def checked_trace(folder, co, symbol, pcs):
    """Use the code-object ID selected by ATT, even with two identical symbols."""
    from asm_opt.core import read, sha
    from ttrace_tools import decode

    trace = decode(folder, pcs, symbol)
    rows = read(next(folder.rglob("code.json")))["code"]
    ids = {r[4] for r in rows}
    require(len(ids) == 1, "ambiguous ATT code object")
    files = list(folder.rglob("*_code_object_id_" + str(ids.pop()) + ".out"))
    require(len(files) == 1 and sha(files[0]) == sha(co), "wrong ATT CO")
    require(trace["complete"] > 0, "no complete ATT wave")
    return trace


def history(m):
    from asm_opt.core import read

    b = m.base
    folder = b.report / "att"
    rows = read(next(folder.rglob("code.json")))["code"]
    pcs = [
        dict(pc=r[5], asm=x.op + ("_e32" if r[0].split()[0] == x.op + "_e32" else ""), id=x.id)
        for r, x in zip((r for r in rows if not r[0].startswith(";")), m.p.code, strict=True)
    ]
    trace = checked_trace(folder, b.co, b.cand["kernel_symbol"], pcs)
    return diagnose(m, trace)
