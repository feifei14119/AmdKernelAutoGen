"""Straight-line, exclusive terminal writes with optional local staging.

The caller owns the proof of exclusive output and the reserved register ABI.
A single dependency DAG preserves both memory orders. Its linear extensions
may overlap subsequent independent LDS traffic with earlier vector stores.
"""
from dataclasses import dataclass, replace
from heapq import heappop, heappush
import re

from gpu_sim.depctr import DRAIN, MODE2, wait_limit
from gpu_sim.engine import simulate
from gpu_sim.isa import parse as sim_parse
from gpu_sim.profile import load
from .analysis import cfg, register_edges, requests
from .core import digest, require
from .depctr import validate
from .frontend import parse
from .isa import registers, resource

_V = re.compile(r"\bv\d+\b")
_STORE = re.compile(r"global_store_b(?:32|64|96|128)\s+(v\d+),\s*"
                    r"(v(?:\d+|\[\d+:\d+\])),\s*s\[\d+:\d+\](?:\s+offset:-?\d+)?")
_LGKM = "s_waitcnt lgkmcnt(0)"
_VS = "s_waitcnt_vscnt null, 0"


@dataclass
class Terminal:
    program: object
    start: int
    body: list
    reserved: list
    scratch: list
    addresses: list
    stores: int
    local: int
    local_fences: set
    credits: dict


def region(source, reserved, *, exclusive_output):
    """Fail closed if an effect, a live-in or the extent cannot be proved."""
    require(exclusive_output is True, "missing exclusive output contract")
    p = parse(source)
    validate(p, mandatory=True)
    code = p.code
    reserved = sorted(set(reserved))
    require(all(isinstance(v, str) and _V.fullmatch(v) for v in reserved), "invalid ABI reservation")
    require(all(not x.stack and "exec" not in x.writes and "exec" not in x.text for x in code),
            "non-flat or masked execution")
    require(not re.search(r"(?m)^\s*\.(?:macro|rept|irp|set|if)\b", source), "source expansion")
    require(code[-1].op == "s_endpgm" and code[-2].text == _VS, "missing terminal VS drain")
    succ, blocks = cfg(p)
    start = next((x.id for x in code[blocks[-2]:] if x.memory in ("ds:W", "global:W")), None)
    require(start is not None and start > blocks[-2], "no closed terminal stream")
    require(not any(x.op.startswith(("flat_", "buffer_", "tbuffer_", "scratch_", "image_",
                                     "exp", "global_atomic", "global_store", "s_store", "s_sendmsg"))
                    for x in code[:start]), "opaque preceding memory")
    observed = list(code)
    observed[start] = replace(code[start], kind="wait")
    incoming = requests(observed, succ)[start]
    require(not incoming["possible"] and not incoming.get("opaque"), "unproved input release")
    clean = False
    for x in code[blocks[-2]:start]:
        if x.op.startswith("v_"):
            clean = False
        if x.op == "s_waitcnt_depctr":
            clean = wait_limit(x.text) == 0
    require(clean, "unproved vector release")
    # Never drop labels, alignment or other assembler directives while splicing.
    physical = source.splitlines()[code[start].line-1:code[-2].line]
    tokens = [line.partition("//")[0].strip() for line in physical]
    require(all(not word.startswith(".") and ":" not in word.split()[0]
                for word in tokens if word), "embedded directive")
    body, used, blocked, addresses = [], set(), set(), set()
    stores = local = 0
    local_fences = set()
    released = False
    for x in code[start:-1]:
        if x.kind == "wait":
            require(x.text in (_LGKM, _VS, DRAIN), "partial or unrelated wait")
            released |= x.text == _LGKM
            continue
        used.update(x.reads + x.writes)
        if x.memory == "global:W":
            m = _STORE.fullmatch(x.text)
            require(m and m[1] not in registers(m[2]), "opaque store")
            addresses.add(m[1])
            blocked.update(registers(m[2]))
            stores += 1
        elif x.memory in ("ds:R", "ds:W"):
            require(resource(x) == x.memory and not re.search(r"\b(?:gds|tfe)\b", x.text),
                    "opaque local transfer")
            if released:
                local_fences.add(len(body))
                released = False
            blocked.update(x.reads + x.writes)
            local += 1
        else:
            require(resource(x) in ("scalar", "vector") and x.writes
                    and "[" not in x.text and "." not in x.text, "opaque arithmetic")
            dst = x.text.split(None, 1)[1].partition(",")[0]
            if resource(x) == "vector":
                require(x.writes == (dst,) and _V.fullmatch(dst), "opaque vector destination")
            else:
                require(re.fullmatch(r"s[0-9]+", dst) and set(x.writes) in ({dst}, {dst, "scc"})
                        and not x.op.endswith("64"), "opaque scalar destination")
        require(not set(x.writes).intersection(reserved), "reserved destination")
        body.append(x.text)
    require(stores > 1, "too few stores")
    prior = {v for x in code[:start] for v in x.reads + x.writes if _V.fullmatch(v)}
    free = sorted(prior - used - set(reserved), key=lambda v: int(v[1:]))
    return Terminal(p, start, body, reserved, free, sorted(addresses-blocked), stores, local,
                    local_fences, load()["assumptions"]["memory_queue"])


def _version(r, depth):
    """Rotate dead destinations in original order. No alias with a live-in."""
    require(type(depth) is int and 0 < depth <= len(r.scratch)+1, "invalid version depth")
    pools = {v: [v] for v in r.addresses}
    if pools:
        for i, reg in enumerate(r.scratch[:depth-1]):
            pools[r.addresses[i % len(pools)]].append(reg)
    index = {v: 0 for v in pools}
    versions, text, renames = {}, [], []
    for i, line in enumerate(r.body):
        op, args = line.split(None, 1)
        dst, comma, src = args.partition(",")
        if dst in pools and op.startswith("v_"):
            inputs = _V.sub(lambda m: versions.get(m[0], m[0]), src)
            index[dst] = (index[dst]+1) % len(pools[dst])
            physical = pools[dst][index[dst]]
            versions[dst] = physical
            if physical != dst:
                renames.append([i, dst, physical])
            line = f"{op} {physical}{comma}{inputs}"
        else:
            line = _V.sub(lambda m: versions.get(m[0], m[0]), line)
        text.append(line)
    return parse("\n".join(text)+"\n").code, renames


def graph(r, depth):
    code, renames = _version(r, depth)
    succ = {x.id: [x.id+1] if x.id+1 < len(code) else [] for x in code}
    parents = [set() for x in code]
    for edge in register_edges(code, succ):
        parents[edge.dst].add(edge.src)
    last = {}
    for x in code:
        # Preserve local access order even for unknown aliases. Preserve
        # arithmetic order for implicit scalar state and address versions.
        stream = x.memory.partition(":")[0] or "arithmetic"
        if stream in last:
            parents[x.id].add(last[stream])
        last[stream] = x.id
    return code, parents, renames


def _order(code, parents, local_lead, address_lead):
    """List scheduling. Lead is expressed in requests, never instruction IDs."""
    children = [[] for x in code]
    pending = [len(row) for row in parents]
    priority, ready = [], []
    cursor = 0
    for x in code:
        i = x.id
        for parent in parents[i]:
            children[parent].append(i)
        shift = local_lead if x.memory.startswith("ds:") else address_lead if not x.memory else 0
        priority.append((cursor-shift, -int(bool(shift)), i))
        cursor += x.memory == "global:W"
        if not pending[i]:
            heappush(ready, priority[i])
    order = []
    while ready:
        _, _, i = heappop(ready)
        order.append(i)
        for j in children[i]:
            pending[j] -= 1
            if pending[j] == 0:
                heappush(ready, priority[j])
    require(len(order) == len(code), "incomplete terminal DAG")
    return order


def _emit(code, order, local_fences, credits):
    """Fence possible asynchronous register hazards and LDS alias boundaries."""
    lines, stores, ds_reads, ds_writes, vector = [], set(), set(), set(), set()
    direction = None
    vs_count = lgkm_count = 0
    for i in order:
        x = code[i]
        if (stores.intersection(x.writes)
                or x.memory == "global:W" and vs_count >= credits["vscnt"]):
            lines.append(_VS)
            stores.clear()
            vs_count = 0
        ds = x.memory.startswith("ds:")
        # graph() preserves the complete DS stream. Retain every source
        # fence, including same-direction reuse, without splitting independent
        # writes and reads issued together by the verified input.
        if ((ds and direction and (i in local_fences
                                  or lgkm_count >= credits["lgkmcnt"]))
                or ds_reads.intersection(x.writes)
                or ds_writes.intersection(x.reads + x.writes)):
            lines.append(_LGKM)
            lgkm_count = 0
            ds_reads.clear()
            ds_writes.clear()
            direction = None
        if x.memory and vector.intersection(x.reads + x.writes):
            lines.append(DRAIN)
            vector.clear()
        lines.append(x.text)
        if ds:
            direction = x.memory
            lgkm_count += 1
            ds_reads.update(x.reads)
            ds_writes.update(x.writes)
        if x.memory == "global:W":
            stores.update(x.reads)
            vs_count += 1
        if x.op.startswith("v_"):
            vector.update(x.reads + x.writes)
    if direction:
        lines.append(_LGKM)
    if vector:
        lines.append(DRAIN)
    lines.append(_VS)
    return lines


def _definitions(code, identities):
    """Symbolically replay concrete register values, including untouched live-ins.

    Tag values by source instruction and result position, independent of the
    physical name. Address operands and vector inputs are ordered; LDS and
    scalar operations never rename and retain every implicit read and write.
    """
    values, facts, memory = {}, {}, {"ds": [], "global": []}
    require(len(code) == len(identities), "instruction count changed")
    for x, i in zip(code, identities):
        def read(reg):
            return values.get(reg, ("entry", reg))

        if x.memory:
            memory[x.memory.split(":")[0]].append(i)
        if resource(x) == "vector":
            args = x.text.split(None, 1)[1].partition(",")[2]
            # Split the original operand text at versionable names. Immediate
            # values, modifiers and the positions of sources stay observable.
            expression = tuple(read(t) if _V.fullmatch(t) else t
                               for t in re.split(r"(\bv\d+\b)", args))
            implicit = sorted(v for v in x.reads if not _V.fullmatch(v))
            facts[i] = x.op, expression, [read(v) for v in implicit]
        elif x.memory == "global:W":
            addr = _STORE.fullmatch(x.text)[1]
            facts[i] = x.op, read(addr), x.text.partition(",")[2], [
                (v, read(v)) for v in x.reads if v != addr]
        else:
            facts[i] = x.text, [(v, read(v)) for v in x.reads], x.writes
        for j, reg in enumerate(x.writes):
            values[reg] = (i, j)
    return facts, memory


def candidate(r, depth, local_lead, address_lead, *, dag=None):
    require(all(type(n) is int and 0 <= n <= r.stores for n in (local_lead, address_lead)),
            "invalid lead")
    code, parents, renamed = dag if dag is not None else graph(r, depth)
    order = _order(code, parents, local_lead, address_lead)
    lines = _emit(code, order, r.local_fences, r.credits)
    p = r.program
    source = p.source.splitlines(keepends=True)
    source[p.code[r.start].line-1:p.code[-2].line] = ["    " + x + "\n" for x in lines]
    text = "".join(source)
    out = parse(text)
    validate(out, mandatory=True)
    require(out.code[:r.start] == p.code[:r.start] and out.code[-1].text == p.code[-1].text
            and [x.text for x in out.code[r.start:-1]] == lines, "terminal splice mismatch")
    original = [x for x in p.code[r.start:-1] if x.kind != "wait"]
    actual = [x for x in out.code[r.start:-1] if x.kind != "wait"]
    require(_definitions(original, range(len(original))) == _definitions(actual, order),
            "terminal reaching definition or memory order changed")
    seen = set()
    for i in order:
        require(parents[i] <= seen, "terminal dependency inversion")
        seen.add(i)
    proof = dict(schema="terminal-stream/1", source_sha256=digest(p.source.encode()),
                 candidate_sha256=digest(text.encode()), start=r.start, reserved=r.reserved,
                 depth=depth, local_lead=local_lead, address_lead=address_lead,
                 graph_sha256=digest([sorted(row) for row in parents]), order_sha256=digest(order),
                 renamed=renamed, stores=r.stores, local=r.local,
                 drains=lines.count(_VS), local_drains=lines.count(_LGKM))
    return text, proof


def replay(source, proof, *, exclusive_output):
    r = region(source, proof["reserved"], exclusive_output=exclusive_output)
    text, expected = candidate(r, proof["depth"], proof["local_lead"], proof["address_lead"])
    require(digest(proof) == digest(expected), "terminal proof mismatch")
    return text


def project(profile, text, start, waves):
    # A terminal path runs once. Use the first iteration, not periodic throughput.
    instructions = [MODE2] + [x.text for x in parse(text).code[start:]]
    result = simulate(profile, sim_parse("\n".join(instructions)), waves=waves, iterations=4, cache="GL2")
    require(not result["diagnostics"], "unsupported terminal timing")
    return result["first_sclk"], sorted(result["warnings"])


def pre_schedule(r):
    """Overlap one publication group with its predecessor's store stream."""
    depth = min(len(r.scratch)+1, r.stores)
    groups = sum(a.memory == "ds:W" and b.memory != a.memory
                 for a, b in zip(r.program.code[r.start:-1], r.program.code[r.start-1:-2]))
    lead = (r.stores + groups-1)//groups if groups > 1 else 0
    return candidate(r, depth, lead, min(depth, r.stores))


def explore(r, initial, *, waves, limit):
    """Explore bounded topological priorities and address live ranges.

    One legal preschedule is always measured; the caller also measures the
    unchanged input. Simulation truncates the *remaining* hardware budget,
    never proves dominance or promotes a schedule.
    """
    require(type(limit) is int and limit > 0, "invalid terminal search budget")
    profile = load()
    source = r.program.source
    baseline, warnings = project(profile, source, r.start, waves)
    jobs, trials, duplicates = {}, [], 0

    def evaluate(job):
        nonlocal duplicates
        text, proof = job
        key = proof["candidate_sha256"]
        if key in jobs or text == source:
            duplicates += 1
            return
        cycles, notes = project(profile, text, r.start, waves)
        warnings.extend(notes)
        trials.append(dict(candidate_sha256=key, cycles=cycles, depth=proof["depth"],
                           local_lead=proof["local_lead"], address_lead=proof["address_lead"]))
        jobs[key] = job

    evaluate(initial)
    depth = initial[1]["depth"]
    while depth:
        dag = graph(r, depth)
        # Vary lead and version pressure separately so admission cost is
        # logarithmic in the number of writes, not a full Cartesian product.
        evaluate(candidate(r, depth, initial[1]["local_lead"], depth, dag=dag))
        depth //= 2
    depth = initial[1]["depth"]
    dag = graph(r, depth)
    lead = r.stores
    while lead:
        evaluate(candidate(r, depth, lead if r.local else 0, lead, dag=dag))
        if r.local:
            evaluate(candidate(r, depth, lead, 0, dag=dag))
        lead //= 2
    evaluate(candidate(r, depth, 0, 0, dag=dag))
    first = initial[1]["candidate_sha256"]
    picked = [first] if first in jobs else []
    for row in sorted(trials, key=lambda t: (t["cycles"], t["depth"], t["local_lead"], t["address_lead"])):
        if len(picked) < limit and row["candidate_sha256"] not in picked:
            picked.append(row["candidate_sha256"])
    report = dict(preschedule_sha256=picked[0] if picked else digest(source.encode()),
                  generated=len(jobs), selected=len(picked), pruned=len(jobs)-len(picked),
                  duplicates=duplicates, waves=waves, profile_sha256=digest(profile),
                  serial_cycles=baseline, warnings=sorted(set(warnings)), trials=trials,
                  policy="first_sclk GL2 terminal suffix, budget only, unchanged input retained")
    return [jobs[k] for k in picked], report
