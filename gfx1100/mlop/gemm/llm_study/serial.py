#!/usr/bin/env python3
"""Serial fixed-GEMM comparison. Without --run this never touches GPU, git or reports."""
import argparse
import csv
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3] / "kernel_gen/gemm"
STUDY = Path(__file__).resolve().parent
BRANCH = "codex/llm-gemm-generality"
PY = [sys.executable, "-B"]
sys.path.insert(0, str(STUDY.parent))
from llm_study import search, table


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def data(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args):
    return subprocess.check_output(["git", *args],cwd=ROOT,text=True).strip()


def guard():
    check(git("branch","--show-current") == BRANCH,"unexpected branch")
    check(git("rev-parse","HEAD") == git("rev-parse","origin/"+BRANCH),"unpublished HEAD or remote mismatch")
    check(not git("status","--porcelain","--",str(STUDY.parent)),"uncommitted study changes")
    check(not git("status","--porcelain","--","S1_design","S2_hip","S3_asm","S6_bench/external"),
          "uncommitted generator or timing changes")
    return git("rev-parse","HEAD")


def publish(head, message, paths):
    check(git("rev-parse","HEAD")==head and git("branch","--show-current")==BRANCH,
          "checkout changed mid-stage")
    files = [os.path.relpath(p, ROOT) for p in paths]
    git("add","--",*files)
    print(git("commit","--only","-m",message,"--",*files),flush=True)
    git("push","origin","HEAD:refs/heads/"+BRANCH)
    return guard()


def store(path, payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("x") as f:
        json.dump(payload,f,indent=2,ensure_ascii=False,allow_nan=False)
        f.write("\n")


def workload(r):
    return {k:int(r[k]) if k in ("m","n","k","lda","ldb","ldc") else r[k]
            for k in ("m","n","k","lda","ldb","ldc","layout","dtype","output")}


def family(r):
    return "decode" if int(r["m"]) < 16 or r["dtype"]=="fp32" else "dense"


def use_llama(r):
    return r["layout"]=="rcr" and r["ldc"]==r["n"] and r["dtype"]!="fp32"


def panel(path,r,names,rounds):
    p=data(path)
    w=workload(r)
    check(p["verified"] is True and p["rounds"]==rounds and p["accumulator"]=="fp32","bad verification")
    check(p["mnk"]==[w[k] for k in "mnk"] and p["ld"]==[w[k] for k in ("lda","ldb","ldc")]
          and all(w[k]==p[k] for k in ("dtype","layout","output")), "wrong problem")
    check(set(p["arms"])==set(names) and set(p["index"])==set(names),"missing or extra arms")
    for name,arm in p["arms"].items():
        samples=arm["samples_us"]
        check(len(samples)==rounds and all(math.isfinite(x) and x>0 for x in samples)
              and statistics.median(samples)==arm["median_us"],"bad timing "+name)
        check(arm["checked"]==2*w["m"]*w["n"] and all(
            math.isfinite(arm[k]) and arm[k]>=0 for k in ("max_abs","max_scaled")), "incomplete numerical checks")
        # fixed.cpp checks cast interval endpoints before accepting a low-precision result.
        cap={"fp32":0.0,"fp16":2**-11,"bf16":2**-8}[w["output"]]
        check(arm["max_scaled"]<=2.0001e-5+cap*1.00003, "numeric tolerance exceeded "+name)
    for name,receipt in p["candidates"].items():
        check(digest(Path(receipt["co"]))==receipt["sha256"],"changed binary "+name)
    return p


def run_one(r,args):
    key=r["problem_id"]
    folder=table.result_dir(key)
    ids=[int(p.stem.split("-")[-1]) for pattern in ("panel-*.json","serial-design-*.json")
         for p in folder.glob(pattern)]
    idx=max(ids,default=0)+1
    check(idx<=999,"stage index overflow")
    phase=f"{idx:03d}"
    resume=getattr(args,"resume_guard",None)
    scratch=resume or Path(tempfile.mkdtemp(prefix=key+"-",dir=args.work))
    if resume:
        phase=f"{max(ids):03d}"
        check(not (folder/f"serial-search-{phase}.json").exists(),"already archived")
        check(not (folder/f"panel-{phase}.json").exists(),"existing comparison")
        check(not (scratch/"external").exists(),"external measurement already started")
    print(key,scratch,flush=True)
    head=guard() if args.run else None
    commands=[]
    def invoke(*parts):
        cmd=list(map(str,[*PY,*parts]))
        commands.append(cmd)
        logfile=scratch/f"stage-{len(commands):02d}.log"
        if resume:
            logfile=scratch/f"resume-{time.time_ns()}.log"
        print(" ".join(cmd),flush=True)
        with logfile.open("x") as stream:
            status=subprocess.run(cmd,cwd=ROOT,stdout=stream,stderr=subprocess.STDOUT)
        if status.returncode:
            print(logfile.read_text()[-3000:],file=sys.stderr)
            raise RuntimeError(f"stage failed ({status.returncode}), see {logfile}")
    directory=scratch/"compiled"
    run=scratch/"search"
    out=scratch/"external"
    if not resume:
        invoke("-m","S3_asm."+family(r),"--mnk",r["m"],r["n"],r["k"],"--ld",r["lda"],r["ldb"],r["ldc"],
               "--layout",r["layout"],"--dtype",r["dtype"],"--output",r["output"],"--count",args.count,"--out",directory)
    p,entries=search.inspect(directory)
    manifest=data(directory/"candidates.json")
    check(p==workload(r),"manifest problem mismatch")
    names={c["name"]:c for c in entries}
    check(len(names)==len(entries) and any(c["kind"]=="hip" for c in entries),"bad manifest")
    for c in entries:
        check(c["candidate"][0]==c["name"],"name mismatch")
        for op in c["isa"]:
            if op.startswith(("global_","ds_","scratch_","flat_","buffer_load","buffer_store","v_permlane","v_swap")):
                check(op in ("global_load_b128","global_store_b128","buffer_load_b128","buffer_store_b128","ds_load_b128","ds_store_b128"),
                      "non-B128 operation "+op)
    design=folder/f"serial-design-{phase}.json"
    if resume:
        check(data(design)["manifest"]==manifest,"resume must match original design")
        remaining,_=search.history(p,entries,run)
        reject=search.rejection(p,remaining,run)
        print("verified guard rejection",reject["arm"],reject["removed"],flush=True)
    if not args.run:
        return
    if not resume:
        store(design,dict(source_commit=head,commands=commands,manifest=manifest))
        head=publish(head,f"Record fixed {family(r)} designs, HIP and matching flat ISA for {key}",[design])
    try:
        invoke(STUDY/"search.py",directory,run,*(["--resume-guard"] if resume else []))
    finally:
        entries,rejections=search.history(p,entries,run)
        for i,record in enumerate(rejections,1):
            quarantine=run/f"rejected-{i:03d}"
            evidence=folder/f"serial-rejected-{phase}-{i:03d}.json"
            payload=dict(record=record,attempt=i)
            if record["panel"]=="confirm":
                payload["discarded_screen"]=data(quarantine/"screen/summary.json")
            if evidence.exists():
                check(data(evidence)==payload,"prior rejection evidence changed")
            else:
                store(evidence,payload)
                head=publish(head,f"Archive rejected address guard and exclude {record['geometry']} for {key}",[evidence])
    names={c["name"]:c for c in entries}
    screen=panel(run/"screen/summary.json",r,names,8)
    ranked=sorted((c["name"] for c in entries if c["kind"]!="hip"),key=lambda n:screen["arms"][n]["median_us"])
    finalists=ranked[:search.FINALIST_LIMIT][::-1]
    confirm=panel(run/"confirm/summary.json",r,finalists,24)
    for receipt,expected in [(screen,names),(confirm,finalists)]:
        check(set(receipt["candidates"])==set(expected),"candidate receipt mismatch")
        for n in expected:
            check(names[n]["co_sha256"]==receipt["candidates"][n]["sha256"],"unmatched CO")
    winner=data(run/"summary.json")
    check(winner.get("rejected",[])==rejections,"rejection evidence mismatch")
    best=min(finalists,key=lambda n:confirm["arms"][n]["median_us"])
    check(winner["winner"]==best and digest(run/"recommended.co")==winner["co_sha256"]==names[best]["co_sha256"]
          and digest(run/"recommended.s")==names[best]["flat"]["sha256"],"winner identity mismatch")
    search_file=folder/f"serial-search-{phase}.json"
    store(search_file,dict(commands=commands[-1:],winner=winner,screen=screen,confirm=confirm))
    head=publish(head,f"Verify fixed candidates and confirm ISA winner for {key}",[search_file])
    external=["ours","hipblas"]
    if r["dtype"]!="fp32":
        external.append("rocwmma")
    if use_llama(r):
        external.append("llama.cpp")
    invoke(STUDY/"rematch.py",run,"--rounds","24","--out",out,*(["--llama"] if use_llama(r) else []))
    summary=out/"summary.json"
    result=panel(summary,r,external,24)
    check(result["candidates"]["ours"]["sha256"]==winner["co_sha256"],"rematch CO mismatch")
    times=table.validate(r,result)
    fastest=min(external[1:],key=times.get)
    ratio=times["ours"]/times[fastest]
    needs_analysis=times["ours"]>1.10*times[fastest]
    archived=folder/f"panel-{phase}.json"
    check(not archived.exists(),"archive collision")
    invoke(STUDY/"table.py","--archive",key,summary,phase)
    invoke(STUDY/"report.py")
    check(data(archived)==result,"archive mismatch")
    with (STUDY/"performance.csv").open() as f:
        record=next(x for x in csv.DictReader(f) if x["problem_id"]==key)
    check(record["status"]==("needs_analysis" if needs_analysis else "measured")
          and record["evidence"]==table.evidence_path(archived),"report mismatch")
    publish(head,f"Compare whole-kernel timing for {key} against {fastest} ({ratio:.4f}x)",
            [archived,STUDY/"performance.csv",STUDY/"index.html"])
    print(f"{key} {times} ratio={ratio:.6f}",flush=True)
    if needs_analysis:
        print("STOP: >10% slower than fastest external arm, analyse before resuming.",flush=True)
        raise SystemExit(10)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--run",action="store_true",help="GPU, archive, commit and push per stage")
    mode.add_argument("--cpu-only",action="store_true",help="compile and audit into temporary work directory")
    parser.add_argument("--work",type=Path,default=Path("/tmp/gfx1100-serial-work"))
    parser.add_argument("--resume-guard",type=Path,help="existing scratch directory with compiled/ and search/; --cpu-only validates without GPU")
    parser.add_argument("--family",choices=["dense","decode","all"],default="all")
    parser.add_argument("--problem",action="append",help="explicit ID, also permits rerunning a prior result")
    parser.add_argument("--count",type=int,default=4)
    parser.add_argument("--limit",type=int)
    parser.add_argument("--deadline",type=float,help="Unix seconds, stop before starting another case")
    args=parser.parse_args()
    check(args.count>0 and (args.limit is None or args.limit>0),"invalid count or limit")
    inventory=table.inventory()
    if args.resume_guard:
        args.resume_guard=args.resume_guard.resolve()
        check(args.resume_guard.parent==args.work.resolve(),"resume outside selected scratch root")
        key=next(k for k in inventory if args.resume_guard.name.startswith(k+"-"))
        check(args.problem in (None,[key]),"resume problem mismatch")
        args.problem=[key]
    if args.problem:
        check(len(set(args.problem))==len(args.problem),"repeated problem")
        todo=[inventory[key] for key in args.problem]
    else:
        todo=[]
        for key,r in inventory.items():
            folder=table.result_dir(key)
            panels=sorted(folder.glob("panel-*.json"))
            if panels:
                times=table.validate(r,data(panels[-1]))
                if args.run and times["ours"]>1.10*min(v for k,v in times.items() if k!="ours"):
                    raise SystemExit("Outstanding analysis, rerun explicitly with --problem "+key)
                continue
            if (folder/"design.json").exists() or (folder/"verification.json").exists():
                print("existing independent workflow:",key,file=sys.stderr)
                continue
            todo.append(r)
    todo=[r for r in todo if args.family in ("all",family(r))][:args.limit]
    print("selected",len(todo),flush=True)
    if not args.run and not args.cpu_only:
        for r in todo:
            print(family(r),r["problem_id"],"llama" if use_llama(r) else "-")
        return
    args.work=args.work.resolve()
    check(args.work.is_relative_to(Path("/tmp")),"work directory must be under /tmp")
    args.work.mkdir(parents=True,exist_ok=True)
    with open(f"/tmp/gfx1100-serial-{os.getuid()}.lock","a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for r in todo:
            if args.deadline is not None and time.time()>=args.deadline:
                raise SystemExit("deadline reached")
            run_one(r,args)


if __name__=="__main__":
    main()
