"""Resource and dependency projections for homogeneous full-wave operation graphs."""
from collections import Counter, deque
from functools import lru_cache
from graphlib import TopologicalSorter
from math import ceil
from .bounds import bank_factor
from .profile import check, read, ROOT
from .write_service import sectors


@lru_cache(maxsize=1)
def calibration():
    fit = read(ROOT / "profiles/write_service.json")
    device = read(ROOT / "profiles/rx7900xtx.json")["device"]
    return dict(fit, backedge=device["assumptions"]["backedge"],
                local_ack=device["traffic"]["write"]["base"])


@lru_cache(maxsize=8192)
def _shape(addresses, width, line, banks, capacity, kind):
    check(width in (4,8,16) and len(addresses)==32 and
          all(type(a) is int and a>=0 and a%width==0 for a in addresses), "invalid lane map")
    if kind=="global_write":
        return sectors(addresses,width,line)
    p=dict(wave=32,bank_bytes=4,lds_banks=banks,lds_per_block=capacity)
    return bank_factor(p,addresses,width,kind=="lds_write")


def schedule(ops, waves, p):
    check(type(waves) is int and 1<=waves<=32, "invalid wave count")
    nodes={x["id"]:x for x in ops}
    check(nodes and len(nodes)==len(ops), "missing or duplicate operations")
    deps={k:v.get("after",()) for k,v in nodes.items()}
    check(all(a in nodes for row in deps.values() for a in row), "unknown dependency")
    order=nodes
    index = {key:i for i,key in enumerate(nodes)}
    if any(index[a]>=index[k] for k,row in deps.items() for a in row):
        order=TopologicalSorter(deps).static_order()
    fit=calibration()
    slots=ceil(waves/p["simds_per_wgp"])
    line=p["line_bytes"]
    active=min(p.get("active_wgps",p["wgp"]),p["wgp"])
    rate=line*active*p["clock_MHz"]/1000
    issue=Counter()
    ports=Counter()
    path={}
    ends={}
    pending=deque()
    serial=0.
    counts=Counter()
    peak_bank=1
    for key in order:
        op=nodes[key]
        kind=op["kind"]
        counts[kind]+=1
        parents=deps[key]
        ready=max((ends[a] for a in parents),default=0.)
        critical=max((path[a] for a in parents),default=0.)
        duration=service=slots
        optimistic=None
        port=kind
        if kind in ("lds_read","lds_write","global_write"):
            width=op["width_B"]
            factor=_shape(tuple(op["addresses"]),width,line,p["lds_banks"],p["lds_per_block"],kind)
            if kind=="global_write":
                counts["lines"]+=factor
                # Per-SIMD return, WGP contention and chip-wide sustained floor
                # are concurrent limits. Include a cold case in the outer envelope.
                service=max(slots, factor*fit["spacing"], factor*waves*fit["shared"])
                # A single acknowledgement already overlaps chip service.
                # The training intercept includes a loop backedge. For an
                # optimistic path use the independent local-ack calibration.
                transfer = factor*fit["spacing"]
                duration=max(service,fit["base"]-fit["backedge"]+transfer)
                optimistic=min(duration,fit["local_ack"])
                # VS counter capacity is a scheduling bound, not a physical FIFO size.
                if len(pending)>=32:
                    ready=max(ready,pending.popleft())
            else:
                port="lds"
                peak_bank=max(peak_bank,factor)
                name=kind[4:]+str(width)
                period=(p["lds_issue"]["instructions"][name]["period"] if "lds_issue" in p
                        else p["lds_service"][name][1]*p["simds_per_wgp"])
                service=max(period*slots, width*32*waves*p["wgp"]*p["clock_MHz"]/
                            (1000*p.get("lds_stream_GBs",{}).get(name,float("inf"))))*factor
                duration=max(service,(p.get("lds_completion_cycles") or p["completion"])[name]+(factor-1)*period)
        elif kind=="barrier":
            service=duration=(p.get("barrier_cycles") or p["barrier"])[str(waves)]
            ready=max(ready,max(ends.values(),default=0))
        else:
            check(kind in ("salu","valu"),"unsupported issue resource")
        start=max(ready,ports[port],ports["dispatch"])
        ports[port]=start+service
        ports["dispatch"]=start+slots
        issue[port]+=service
        issue["dispatch"]+=slots
        path[key]=critical+(optimistic if optimistic is not None else duration)
        ends[key]=start+duration
        if kind=="global_write":
            pending.append(ends[key])
        if kind=="barrier":
            ports["dispatch"]=ends[key]
        serial+=duration
    # Saturation constrains aggregate volume, not the local start gap.
    # A burst can queue while prior transactions drain across the chip.
    issue["chip_write"]=counts["lines"]*waves*rate/p["gl2_write_GBs"]
    lower=max(max(path.values()),max(issue.values()))
    estimate=max(lower,max(ends.values()))
    cold=counts["lines"]*waves*rate/p["dram_write_GBs"]
    return dict(lower=lower,estimate=estimate,upper=max(estimate,serial+cold),certified=False,
                evidence=dict(operations=dict(counts),resource_cycles=dict(issue),
                              dependency=max(path.values()),cold_stream=cold,
                              max_bank_factor=peak_bank,training=fit["digest"],
                              scope="VS acknowledgement; empirical, not a visibility guarantee"))
