"""Synthetic CPU-only replay tests for the optional external-context panel."""
import csv
import json
from statistics import median

import pytest
from . import context_confirm as c


def dump(path, value):
    path.write_text(json.dumps(value))


def panel(path, p, choices, costs, rounds, extra=()):
    path.mkdir()
    order = [x["name"] for x in choices] + list(extra)
    candidates = {}
    for x in choices:
        name, co, symbol, grid, threads = x["candidate"]
        candidates[name] = dict(co=co, symbol=symbol, grid=grid, threads=threads,
                                abi=c.search.GUARD, sha256=x["co_sha256"])
    arms = {}
    for i, name in enumerate(order):
        # Position cost exceeds the difference between two candidates.
        values = [costs.get(name, 0.01)+i+j/100 for j in range(rounds)]
        arms[name] = dict(samples_us=values, median_us=median(values),
                          checked=2*p["m"]*p["n"], max_abs=0, max_scaled=0)
    with (path/"samples.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerow(["round","arm","us"])
        for r in range(rounds):
            for j in range(len(order)):
                i = (r+j)%len(order)
                writer.writerow([r,i,arms[order[i]]["samples_us"][r]])
    mnk = [p[x] for x in "mnk"]
    dump(path/"summary.json",dict(mnk=mnk, ld=[p[k] for k in ("lda","ldb","ldc")],
         dtype=p["dtype"], layout=p["layout"], output=p["output"], accumulator="fp32",
         verified=True, clock="auto", candidates=candidates, index=order, arms=arms,
         rounds=rounds, device="test", graph_execution="test", executable="e"*64,
         benchmark=dict(source="test", rocWMMA="test", hipcc=1),
         **c.fixed.rotation(mnk,p["dtype"],1024)))


def setup(tmp_path, monkeypatch, count=3):
    job, dest = tmp_path/"job", tmp_path/"context"
    compiled, run = job/"compiled", job/"search"
    compiled.mkdir(parents=True)
    run.mkdir()
    p = dict(m=48,n=80,k=96,lda=112,ldb=128,ldc=96,layout="rcr",dtype="fp16",output="fp32")
    entries = []
    for i in range(count):
        name = f"entry{i}"
        folder = compiled/name
        folder.mkdir()
        (folder/"x.s").write_text(name)
        (folder/"x.co").write_text(name)
        co = folder/"x.co"
        flat = dict(co="x.co", source="x.s", sha256=c.digest(co), co_sha256=c.digest(co),
                    sched_mode=0)
        entries.append(dict(name=name, candidate=[name,str(co),name+"__"+c.search.GUARD,3,32],
                            kind="asm", directory=name, flat=flat, isa={}, **flat))
    dump(compiled/"candidates.json",dict(plans=[dict(problem=p)],candidates=entries))
    panel(run/"screen",p,entries,{x["name"]:1 for x in entries},8)
    finalists = entries[:c.search.FINALIST_LIMIT][::-1]
    panel(run/"confirm",p,finalists,{x["name"]:1 for x in entries},24)
    first = finalists[0]
    (run/"recommended.co").write_text(first["name"])
    (run/"recommended.s").write_text(first["name"])
    dump(run/"summary.json",dict(problem=dict(p,ld=[112,128,96]),output=p["output"],
         winner=first["name"],kernel=first["candidate"][2],grid=3,threads=32,
         co_sha256=first["co_sha256"],trials=count,rejected=[],sched_mode=0,isa={}))

    def simulate(p,path,choices):
        panel(path,p,choices,{x["name"]:1+i/10 for i,x in enumerate(entries)},24,c.external(p))
    monkeypatch.setattr(c,"measure",simulate)
    return job,dest


@pytest.mark.parametrize("count",[1,2,3,5])
def test_balanced_slots_and_offline_verification(tmp_path, monkeypatch, count):
    job,dest = setup(tmp_path,monkeypatch,count)
    summary = c.confirm(job,dest,gpu=True)
    assert summary["winner"]=="entry0"
    n=min(count,c.search.FINALIST_LIMIT)
    panels=summary["context"]["panels"]
    assert len(panels)==n
    for i in range(n):
        assert sorted(x["order"].index(f"entry{i}") for x in panels)==list(range(n))
    assert c.confirm(job,dest)==summary
    with pytest.raises(FileExistsError):
        c.confirm(job,dest,gpu=True)
    with pytest.raises(ValueError,match="outside"):
        c.confirm(job,job/"context",gpu=True)


@pytest.mark.parametrize("field", ["grid","threads","symbol","sha256","order","raw",
                                    "external","device","host","numerical","missing"])
def test_invalid_measurements_cannot_publish(tmp_path,monkeypatch,field):
    job,dest = setup(tmp_path,monkeypatch)
    simulate = c.measure
    def corrupt(p,path,choices):
        simulate(p,path,choices)
        if path.name!="rotation-01":
            return
        f=path/"summary.json"
        obj=c.data(f)
        name=choices[0]["name"]
        if field=="raw":
            (path/"samples.csv").write_text("round,arm,us\n")
        elif field=="order":
            obj["index"].reverse()
        elif field=="missing":
            del obj["candidates"][name]
        elif field=="external":
            del obj["arms"]["hipblas"]
        elif field=="device":
            obj["device"]="different"
        elif field=="host":
            obj["executable"]="f"*64
        elif field=="numerical":
            obj["arms"][name]["max_scaled"]=1.0
        else:
            obj["candidates"][name][field]=0
        dump(f,obj)
    monkeypatch.setattr(c,"measure",corrupt)
    with pytest.raises(ValueError):
        c.confirm(job,dest,gpu=True)
    assert not (dest/"summary.json").exists()


@pytest.mark.parametrize("dtype,layout,ldc,expected",[
    ("fp32","rrr",48,["hipblas"]),
    ("bf16","rrr",48,["hipblas","rocwmma"]),
    ("bf16","rcr",56,["hipblas","rocwmma"]),
    ("fp16","rcr",48,["hipblas","rocwmma","llama.cpp"])])
def test_external_eligibility(dtype,layout,ldc,expected):
    assert c.external(dict(n=48,dtype=dtype,layout=layout,ldc=ldc))==expected
