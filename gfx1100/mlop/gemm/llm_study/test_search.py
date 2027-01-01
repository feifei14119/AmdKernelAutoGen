"""CPU tests for restart after an explicitly attributed S6 address rejection."""
import json
import subprocess
from pathlib import Path

import pytest

from . import search


def save(file, data):
    file.write_text(json.dumps(data))


@pytest.fixture
def panels(tmp_path, monkeypatch):
    p = dict(m=16,n=32,k=64,lda=64,ldb=64,ldc=32,dtype="bf16",layout="rcr",output="fp32")
    entries = []
    for geom in ("first","next","last"):
        for kind in ("hip","row","column"):
            name = geom+"_"+kind
            symbol = geom if kind=="hip" else geom+"__b128_guard_v1"
            folder = tmp_path/geom
            folder.mkdir(exist_ok=True)
            for ext in (".s",".co"):
                (folder/(kind+ext)).write_text(name)
            entries.append(dict(name=name,kind=kind,directory=geom,sched_mode="compiler" if kind=="hip" else 0,
                                candidate=[name,str(folder/(kind+".co")),symbol,"2","32"],
                                abi=["b128_guard_v1"] if kind!="hip" else ["legacy"],
                                co_sha256=search.sha256(name.encode()).hexdigest(),isa={},
                                flat=dict(source=kind+".s")))
    monkeypatch.setattr(search,"inspect",lambda directory:(p,entries))
    attempts = []
    reject = {}

    def fake(cmd, cwd, check):
        assert check and "--ours-only" in cmd
        dest = Path(cmd[cmd.index("--out")+1])
        dest.mkdir()
        rounds = int(cmd[cmd.index("--rounds")+1])
        names = [cmd[i+1] for i,v in enumerate(cmd) if v=="--candidate"]
        attempts.append((dest.name,names,rounds))
        choices = {c["name"]:c for c in entries}
        candidates = {}
        for name in names:
            c = choices[name]
            candidates[name] = dict(co=c["candidate"][1],symbol=c["candidate"][2],grid=2,threads=32,
                                    sha256=c["co_sha256"],abi="gemm9" if c["kind"]=="hip" else search.GUARD)
        receipt = dict(mnk=[16,32,64],ld=[64,64,32],dtype="bf16",layout="rcr",output="fp32",
                       index=names,candidates=candidates,executable="b"*64)
        if len(attempts) in reject:
            bad = reject[len(attempts)]
            i = names.index(bad)
            err = (f"b128_guard_v1 rejected address failed (6) fixed.cpp:189 stage=warmup "
                   f"arm={i} round=3 slot=1 warm_graph=2 ring=2\n"
                   "A base=0x1000 slot_bytes=2048 total_bytes=4096\n"
                   "B base=0x2000 slot_bytes=4096 total_bytes=8192\n"
                   "C base=0x4000 slot_bytes=2048 total_bytes=4096\n")
            save(dest/"failure.json",dict(receipt,verified=False,returncode=1,stderr=err,ring=2,warm=128))
            raise subprocess.CalledProcessError(1,cmd)
        arms = {name:dict(checked=1024,median_us=i+1,samples_us=[i+1]*rounds,
                          max_abs=0,max_scaled=0) for i,name in enumerate(names)}
        save(dest/"summary.json",dict(receipt,verified=True,rounds=rounds,arms=arms))

    monkeypatch.setattr(search.subprocess,"run",fake)
    return tmp_path, tmp_path/"run", attempts, reject, p, entries, fake


def test_reject_screen_then_confirm_restarts_every_panel(panels):
    root,out,calls,reject,p,all_entries,_ = panels
    reject.update({1:"first_column",3:"next_row"})
    search.search(root,out)
    assert [(stage,len(names),rounds) for stage,names,rounds in calls]==[
        ("screen",9,8),("screen",6,8),("confirm",4,24),("screen",3,8),("confirm",2,24)]
    assert calls[-2][1]==["last_hip","last_row","last_column"]
    remaining,records = search.history(p,all_entries,out)
    assert [c["name"] for c in remaining]==calls[-2][1]
    assert [x["geometry"] for x in records]==["first","next"]
    assert (out/"rejected-001/screen/failure.json").exists()
    assert (out/"rejected-002/screen/summary.json").exists()
    assert (out/"rejected-002/confirm/failure.json").exists()
    assert search._read(out/"summary.json")["rejected"]==records


def test_explicit_resume_preserves_failed_log(panels):
    root,out,calls,reject,p,entries,fake=panels
    out.mkdir()
    reject[1]="first_row"
    with pytest.raises(subprocess.CalledProcessError):
        fake(["--ours-only","--out",out/"screen","--rounds",8,
              *(x for c in entries for x in ("--candidate",c["name"]))],root,True)
    log=(out/"screen/failure.json").read_bytes()
    search.search(root,out,resume_guard=True)
    assert (out/"rejected-001/screen/failure.json").read_bytes()==log
    assert calls[1][0]=="screen" and not any(n.startswith("first") for n in calls[1][1])
    with pytest.raises(ValueError,match="completed"):
        search.search(root,out,resume_guard=True)


@pytest.mark.parametrize("invalid",["hip","fault","numeric","marker","extra","slot","arm","phase","digest","abi","mnk","signal"])
def test_unattributed_failure_never_retries(panels,monkeypatch,invalid):
    root,out,calls,reject,_,_,fake=panels
    reject[1]="first_hip" if invalid=="hip" else "first_row"

    def corrupt(cmd,cwd,check):
        try:
            fake(cmd,cwd,check)
        except subprocess.CalledProcessError as exc:
            path = out/"screen/failure.json"
            f = search._read(path)
            if invalid=="fault":
                f["stderr"]=f["stderr"].replace("b128_guard_v1 rejected address failed (6)",
                                                 "hipStreamSynchronize(s) failed (700)")
            if invalid in ("numeric", "marker"):
                error = "mismatch arm 1" if invalid=="numeric" else "corrupt rejection marker"
                f["stderr"]=f["stderr"].replace("b128_guard_v1 rejected address",error)
            if invalid=="extra":
                f["stderr"]+="GPU page fault\n"
            if invalid=="slot":
                f["stderr"]=f["stderr"].replace("slot=1","slot=2")
            if invalid=="arm":
                f["index"].reverse()
            if invalid=="phase":
                f["stderr"]=f["stderr"].replace("stage=warmup","stage=unknown")
            if invalid=="digest":
                f["candidates"]["first_row"]["sha256"]="0"*64
            if invalid=="abi":
                f["candidates"]["first_row"]["abi"]="gemm9"
            if invalid=="mnk":
                f["mnk"][1]=48
            if invalid=="signal":
                exc.returncode=-11
            save(path,f)
            raise

    monkeypatch.setattr(search.subprocess,"run",corrupt)
    with pytest.raises((ValueError,subprocess.CalledProcessError)):
        search.search(root,out)
    assert len(calls)==1 and (out/"screen/failure.json").exists()
    assert not (out/"summary.json").exists()


def test_exhausted_search_keeps_all_evidence(panels):
    root,out,calls,reject,p,entries,_=panels
    reject.update({1:"first_row",2:"next_column",3:"last_row"})
    with pytest.raises(ValueError,match="no surviving"):
        search.search(root,out)
    assert len(calls)==3 and not (out/"recommended.co").exists()
    assert search.history(p,entries,out)[0]==[]

def test_failure_precedes_any_timing_summary(panels,tmp_path):
    _,_,_,_,p,entries,_ = panels
    save(tmp_path/"failure.json", {"verified":False})
    save(tmp_path/"summary.json", {"verified":True})
    with pytest.raises(ValueError,match="failed panel cannot rank"):
        search._rank(p,entries,tmp_path,8)
