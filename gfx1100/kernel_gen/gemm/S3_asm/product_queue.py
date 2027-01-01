"""VMcnt translation for full-mask, read-only Design products on gfx1100.

The dependency plan and physical verification are independent. The former
uses IR event versions, the latter checks actual VGPRs in the final CFG.
"""

from collections import deque

from asm_opt.analysis import cfg
from asm_opt.core import require
from asm_opt.depctr import MODE2
from asm_opt.frontend import parse
from asm_opt.isa import instruction_prefetch
from asm_opt.micro.ordered_loads import _kind

MAX_WAIT = 62  # GFX11 S_WAITCNT VM=63 means *no* VM wait.


def full_waves(r):
    return all(r.rows[x] * r.chunks % r.threads == 0 for x in r.rings)


def inherited_suffixes(r):
    """Guaranteed younger requests at entry, for ALL inherited dependencies.

    Unroll symbolically from the actual prime until (phase, live versions,
    saturated ages) repeats. Offset zero denotes this physical step, including
    when an IR round contains several steps. Lose no dependencies hidden by
    local wait coalescing. Tails still use the conservative original drain.
    """
    conservative = [0] * r.period
    if not full_waves(r):
        return conservative
    if any("max_outstanding" in row for row in r.core if row["op"] == "wait_vmem"):
        return conservative
    limits = [None] * r.period
    pending = {}

    def key(event, offset):
        tag, t, sub = event
        return tag, t - offset, sub

    def issue(step, offset):
        count = 2 if "fragment" in step else r.packs[step["operand"]]
        for k in pending:
            pending[k] = min(MAX_WAIT, pending[k] + count)
        name = key(step["id"], offset)
        require(name not in pending, "duplicate VM producer version")
        pending[name] = 0

    for row in r.prime:
        if row["op"] == "global_load":
            issue(row, 0)
    phase = 0
    seen = set()
    while True:
        state = (phase, tuple(sorted(pending.items())))
        if state in seen:
            break
        seen.add(state)
        offset = phase % r.batch
        entry = pending.copy()
        local = set()
        for row in r.steps[offset]:
            if row["op"] == "global_load":
                issue(row, offset)
                local.add(key(row["id"], offset))
            elif row["op"] == "wait_vmem":
                for ref in row["after"]:
                    name = key(ref, offset)
                    if name in local:
                        continue
                    if name not in entry:
                        return conservative
                    limits[phase] = min(
                        MAX_WAIT if limits[phase] is None else limits[phase],
                        entry[name],
                    )
        pending = {
            (tag, t - 1, sub): age for (tag, t, sub), age in pending.items() if t > 0
        }
        phase = (phase + 1) % r.period
    return [v or 0 for v in limits]


def verify_queue(source):
    """Prove all prologue, steady, backedge and tail paths to the exit drain.

    GFX11 Guide 2.4, 4.3.5–6, 5.3 Table 77. The only VM requests are
    ordered GLOBAL reads from immutable inputs. The barrier protects LDS
    (RDNA3 ISA 16.5), so every publishing path must drain LGKM separately.
    No store to the global address space is allowed before exit.
    """
    p = parse(source)
    require(p.code[0].text == MODE2, "expected Mode 2")
    start = next((x.id for x in p.code if x.op.startswith("global_load")), None)
    require(start is not None and ".Lconsume" in p.labels, "no VM scope")
    stop = p.labels[".Lconsume"]
    require(
        start < stop and p.code[stop].text == "s_waitcnt vmcnt(0) lgkmcnt(0)",
        "VM exit not drained",
    )
    succ, _ = cfg(p)
    for x in p.code[1:start]:
        # Nothing before the first ordinary load may contribute to VMcnt,
        # change the mask, or bypass our only proven entry.
        setup = (x.id == 1 and instruction_prefetch(x)) or x.op in (
            "s_load_b32",
            "s_load_b64",
            "s_load_b128",
            "v_readfirstlane_b32",
            "s_branch",
            "s_cbranch_scc1",
        )
        require(
            (setup or _kind("vm", x) is not None and not x.memory)
            and not ("exec" in x.writes or "exec" in x.op)
            and all(j <= start for j in succ[x.id]),
            "unexpected VM entry",
        )
    require(
        all(j > stop for x in p.code[stop + 1 :] for j in succ[x.id]),
        "unexpected VM re-entry",
    )
    todo = deque([(start, (), False)])
    seen = set()
    visited = set()
    while todo:
        i, queue, lds = todo.popleft()
        if (i, queue, lds) in seen:
            continue
        seen.add((i, queue, lds))
        require(start <= i <= stop, "VM path escapes without drain")
        visited.add(i)
        x = p.code[i]
        kind = _kind("vm", x)
        require(
            kind is not None or x.op in ("s_branch", "s_cbranch_scc1"),
            "unsupported VM queue event",
        )
        if isinstance(kind, int):
            queue = queue[-kind:] if kind else ()
        if _kind("lgkm", x) == 0:
            lds = False
        if x.memory in ("ds:R", "ds:W"):
            lds = True
        if kind == "barrier":
            require(not lds, "LDS publication before drain")
        if i == stop:
            require(not queue and not lds, "outstanding reads on exit")
            continue
        # Protect result consumers, overwrites and all address VGPRs.
        # Scalar base reads are synchronous with respect to subsequent SALU
        # writes (no software SGPR WAR rule for GLOBAL, Table 77). Never
        # infer a VGPR release from a scalar pointer update.
        touched = set(x.reads + x.writes)
        writes = {r for r in x.writes if r.startswith("v")}
        if any(r.startswith("v") for r in touched):
            for j in queue:
                require(
                    not touched.intersection(p.code[j].writes)
                    and not writes.intersection(p.code[j].reads),
                    "VM producer still live at " + str(i),
                )
        if kind == "read":
            queue = queue + (i,)
            # No artificial depth cap: any producer repeated before a wait
            # would first fail the WAW check. The state space is finite.
        require(succ[i], "missing VM exit")
        todo.extend((j, queue, lds) for j in succ[i])
    require(visited == set(range(start, stop + 1)), "unproven VM instruction")
