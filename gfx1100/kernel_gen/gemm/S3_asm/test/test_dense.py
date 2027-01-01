"""CPU proofs for dense Wave32 address generation, waits and compile receipts."""
from dataclasses import replace
import operator
import re

import pytest

from S1_design.dense import Plan, Problem, explore
from S3_asm.dense import LLVM, SCHEDULES, generate, parse, render, _addresses


def addresses(plan, tg, tid):
    """Execute actual generated integer address instructions on one lane."""
    reg = {"s2": tg, "v0": tid}
    for inst in _addresses(plan):
        op,dst,*src = inst.replace(",", "").split()
        if op == "s_cmp_ge_u32":
            reg["scc"] = reg[dst] >= int(src[0])
            continue
        reg[dst] = {
            "s_lshr_b32": operator.rshift, "s_and_b32": operator.and_,
            "s_mul_hi_u32": lambda a,b: a*b>>32, "s_mul_i32": operator.mul,
            "s_add_u32": operator.add, "s_sub_u32": operator.sub,
            "s_cselect_b32": lambda a,b: a if reg["scc"] else b,
            "s_mov_b32": lambda a: a, "v_lshrrev_b32": lambda a,b: b>>a,
            "v_lshlrev_b32": lambda a,b: b<<a, "v_mul_lo_u32": operator.mul,
            "v_lshl_add_u32": lambda a,b,c: (a<<b)+c, "v_and_b32": operator.and_,
            "v_add_nc_u32": operator.add,
        }[op](*(reg[a] if a in reg else int(a,0) for a in src))
    return reg


@pytest.mark.parametrize("layout,relay", [("rcr", False), ("rcr", True), ("rrr", False)])
def test_padded_offsets(layout,relay):
    p = Problem(128,192,96,"bf16","fp32",104,200,204,layout)
    t = Plan(p,2,2,2,2,1,relay)
    t.validate()
    outputs = set()
    for tg in range(t.grid):
        for wave in range(t.threads//32):
            row = (tg//(p.n//t.bn)*t.waves_m+wave//t.waves_n)*16*t.rows
            col = (tg%(p.n//t.bn)*t.waves_n+wave%t.waves_n)*16*t.cols
            regs = [addresses(t,tg,32*wave+l) for l in range(32)]
            shared = {}
            if t.rrr:
                for reg in regs[:4*t.cols]:
                    for j in range(8):
                        address = reg["v11"] + 16*j
                        assert address < t.lds and address not in shared
                        shared[address] = reg["v10"] + 2*j
            if relay:
                for reg in regs:
                    for offset in (0,16):
                        address = reg["v11"] + offset
                        assert address < t.lds and address not in shared
                        shared[address] = address%1024
            for lane, reg in enumerate(regs):
                l = lane%16
                for i in range(t.rows):
                    assert reg[f"v{16+i}"] == 2*(row+i*16+l)*p.lda
                for j in range(t.cols):
                    n = col+j*16+l//2+8*(l%2)
                    if t.rrr:
                        for h in range(2):
                            pos = reg["v12"]+256*(j+h*t.cols)
                            assert shared[pos] == 2*(8*h*p.ldb+n)
                    else:
                        assert reg[f"v{16+t.rows+j}"] == 2*n*p.ldb
                if relay:
                    for h in range(2):
                        assert shared[reg["v12"]+h*512] == 16*lane+h*512
                for i in range(t.rows):
                    for j in range(t.cols):
                        base = reg["v9"]+64*(i*p.ldc+j)
                        for h in range(2):
                            dst = base+h*(32*p.ldc if relay else 16)
                            assert dst % 16 == 0 and dst not in outputs
                            outputs.add(dst)
    assert outputs == {4*(m*p.ldc+n) for m in range(p.m) for n in range(0,p.n,4)}


@pytest.mark.parametrize("schedule", SCHEDULES)
@pytest.mark.parametrize("k,depth,ahead", [(16,1,False),(32,2,False),(48,1,False),(96,2,False),(32,2,True),(96,2,True)])
def test_k_queue(schedule,k,depth,ahead):
    p = Problem(32,64,k,"fp16","fp16",k+8,k+16,72)
    t = Plan(p,2,4,1,1,depth,ahead_b=ahead)
    replay_k(t,schedule,0)


@pytest.mark.parametrize("schedule", SCHEDULES)
@pytest.mark.parametrize("depth,ahead",[(1,False),(2,False),(2,True)])
def test_staggered_queue(schedule,depth,ahead):
    p = Problem(64,320,128,"bf16","bf16",136,144,328)
    t = Plan(p,2,4,1,1,depth,group_m=2,ahead_b=ahead,stagger_k=32)
    for tg in range(t.grid):
        replay_k(t,schedule,tg)
    for bad in (replace(t,stagger_k=8),replace(t,stagger_k=128),
                replace(t,problem=replace(p,k=96))):
        with pytest.raises(ValueError):
            bad.validate()


def replay_k(t,schedule,tg):
    k,depth=t.problem.k,t.depth
    pgm = parse(render(t,schedule)[1])
    index = tg//t.group_m%(t.problem.n//t.bn)
    start = index*t.stagger_k%k//16
    regs = addresses(t,tg,0)
    steps = {s:regs.get(s,0)//32 for s in ("s4","s6")}
    assert steps["s4"]==steps["s6"]==start
    pc, periods = 0,k//(16*depth)
    pending, ready, seen = [], {}, {}
    while True:
        inst = pgm.code[pc]
        pc += 1
        if inst.op == "s_endpgm":
            break
        if inst.op == "s_sub_u32" and inst.text.startswith("s_sub_u32 s20"):
            periods -= 1
        if inst.op == "s_branch" or (inst.op == "s_cbranch_scc1" and periods == 0):
            pc = pgm.labels[inst.text.split()[-1]]
        if inst.text.startswith(("s_add_u32 s4,","s_add_u32 s6,")):
            steps[inst.text.split()[1].rstrip(",")] += int(inst.text.split()[-1],0)//32
        if inst.text.startswith(("s_and_b32 s4, s4,","s_and_b32 s6, s6,")):
            steps[inst.text.split()[1].rstrip(",")] &= int(inst.text.split()[-1],0)//32
        if inst.op == "buffer_load_b128":
            step = steps["s4" if "s[40:43]" in inst.text else "s6"] + int(inst.text.split("offset:")[-1])//32
            assert step*16 < k
            v = int(re.search(r"v\[(\d+):",inst.text)[1])
            pending.append((v,step))
        if inst.text.startswith("s_waitcnt vmcnt"):
            left = int(re.search(r"vmcnt\((\d+)\)",inst.text)[1])
            assert left <= len(pending)
            while len(pending)>left:
                v,s = pending.pop(0)
                ready[v] = s
        if inst.op.startswith("v_wmma"):
            d,b,a,c = map(int,re.findall(r"v\[(\d+):",inst.text))
            assert d == c
            expected = seen.get(d,0)
            for v in (a,a+4,b,b+4):
                assert ready[v] == (expected+start)%(k//16)
                assert all(v != x for x,_ in pending)
            seen[d] = expected+1
    assert not pending and len(seen) == t.rows*t.cols and set(seen.values()) == {k//16}


def test_legality_and_selection():
    p = Problem(128,192,96,"fp16","fp32",104,104,196)
    for changes in (dict(lda=97),dict(ldc=194),dict(ldb=88),dict(m=17),dict(k=24),
                    dict(dtype="fp32"),dict(layout="rrc"),dict(output="bf16")):
        with pytest.raises(ValueError):
            replace(p,**changes)
    plans = explore(p)
    assert len({t.symbol for t in plans}) == 4
    assert replace(plans[0],relay=True) in plans
    for t in plans:
        t.validate()


@pytest.mark.skipif(not (LLVM/"clang").exists(), reason="ROCm compiler required")
@pytest.mark.parametrize("layout,dt,out", [("rcr","fp16","fp32"),("rrr","bf16","bf16")])
def test_compiled_variants(tmp_path,layout,dt,out):
    p = Problem(64,96,80,dt,out,96,304,104,layout)
    variants = generate(p,tmp_path,count=2)["candidates"]
    for c in variants:
        if c["kind"] != "hip":
            assert c["sched_mode"] == c["flat"]["sched_mode"] == 0
            assert c["co_sha256"] == c["flat"]["co_sha256"]
        for op in c["isa"]:
            if op.startswith(("ds_", "global_", "buffer_load", "buffer_store")):
                assert op.endswith("_b128")


@pytest.mark.parametrize("k,depth,cols", [(80,1,1),(96,2,2),(192,4,1),(256,8,1)])
def test_rrr_batched_slabs_and_progression(k,depth,cols):
    p = Problem(64,96,k,"bf16","bf16",k+8,104,104,"rrr")
    t = Plan(p,1,cols,2,1,depth)
    t.validate()
    for wave in range(2):
        lanes = [addresses(t,1,32*wave+l) for l in range(32)]
        lds = {}
        for reg in lanes[:4*cols*depth]:
            for j in range(8):
                pos = reg["v11"]+16*j
                assert pos not in lds and wave*t.lds//2 <= pos < (wave+1)*t.lds//2
                lds[pos] = reg["v10"]+2*j
        assert len(lds)==32*cols*depth
        for l,reg in enumerate(lanes):
            for slab in range(2*depth):
                for j in range(cols):
                    pos = reg["v12"]+256*(j+slab*cols)
                    n = t.bn+16*j+(l%16)//2+8*(l%2)
                    assert lds[pos] == 2*(slab*8*p.ldb+n)
    _,flat = render(t,"batch")
    assert f"s_add_u32 s4, s4, {32*depth}\n" in flat
    assert f"s_add_u32 s6, s6, {32*depth*p.ldb}\n" in flat
    assert f"s_mov_b32 s20, {k//(16*depth)}\n" in flat
    assert flat.count("v_perm_b32")==32 and flat.count("ds_store_b128")==8
    assert flat.count("ds_load_b128")==2*cols*depth
    assert flat.count("v_wmma_f32")==cols*depth
    waits = list(map(int,re.findall(r"vmcnt\((\d+)\)",flat.split(".Lbad_address:")[0])))
    assert waits==list(range(2*depth,-1,-2))


def test_rrr_wave_and_counter_limits():
    p = Problem(128,96,256,"fp16","fp32",264,104,104,"rrr")
    with pytest.raises(ValueError,match="VM counter"):
        Plan(p,4,1,1,1,8).validate()
    with pytest.raises(ValueError,match="one wave"):
        Plan(p,1,2,1,1,8).validate()
    odd = replace(p,k=80)
    with pytest.raises(ValueError,match="depth"):
        Plan(odd,1,1,1,1,2).validate()
    assert {t.depth for t in explore(odd,100)}=={1}


@pytest.mark.parametrize("layout", ["rcr","rrr"])
def test_guard_and_failure_path(layout):
    p = Problem(128,96,256,"bf16","fp32",264,264,104,layout)
    t = explore(p,1)[0]
    _,flat = render(t,"column")
    main,abort = flat.split(".Lbad_address:")
    assert "s_barrier" not in flat
    assert "s_load_b64 s[52:53], s[0:1], 48" in main
    assert "buffer_store_b128 v[1:4], v0, s[52:55], 0 offen" in abort
    assert "s_waitcnt vmcnt(0) lgkmcnt(0)" in abort
    assert "s_waitcnt_vscnt null, 0" in abort
    checked = set()
    for line in main.splitlines():
        if "v_alignbit_b32" in line:
            checked.add(line.split(", ")[1])
        elif "buffer_load_b128" in line:
            assert line.split(", ")[1] in checked
        elif "buffer_store_b128" in line:
            assert line.split(", ")[1] in checked
    assert main.count("v_alignbit_b32") == main.count("s_cbranch_scc1 .Lbad_address")


def test_guard_detects_packed_data_and_alignment_errors():
    from S3_asm.address_guard import check
    last = 127*9728
    code = list(check(16,last))
    assert code[:2] == ["v_alignbit_b32 v14, v16, v16, 4",
                        f"v_cmp_gt_u32_e64 s34, v14, {last//16}"]
    for x in (0,last,last+16,0xffffffff,*range(1,16),0xbf40bf80,0xbf603f80,0xbec00000):
        rotated = ((x << 32 | x)>>4) & 0xffffffff
        assert (rotated > last//16) == (x > last or x%16!=0)


def test_raw_srd_extent():
    from S3_asm.address_guard import RAW_WORD3, sizes
    assert RAW_WORD3 >> 28 == 3 and RAW_WORD3 & (1<<23) == 0
    p = Problem(64,96,128,"bf16","fp32",136,152,100)
    assert sizes(p) == (64*136*2,96*152*2,64*100*4,16)
    assert sizes(replace(p,layout="rrr")) == (64*136*2,128*152*2,64*100*4,16)
    with pytest.raises(ValueError,match="NUM_RECORDS"):
        sizes(replace(p,lda=2**25))


@pytest.mark.skipif(not (LLVM/"clang").exists(), reason="ROCm compiler required")
def test_linked_srd_and_oob_status(tmp_path):
    from S3_asm.address_guard import audit_raw
    from S3_asm.dense import _run
    p = Problem(64,96,128,"bf16","fp32",136,152,100)
    c = generate(p,tmp_path,count=1,schedules=["column"])["candidates"][-1]
    dump = _run([LLVM/"llvm-objdump","-d",c["candidate"][1]])
    audit_raw(dump,p)
    with pytest.raises(ValueError,match="barrier"):
        audit_raw(dump.replace("s_endpgm","s_barrier\n    s_endpgm"),p)
    for source,bad in (("0x31004000","0x21004000"),("B8A203C3","B8A203C2"),
                       ("E05C0000","E05C0004"),("084C","044A")):
        assert source in dump
        with pytest.raises(ValueError):
            audit_raw(dump.replace(source,bad),p)


@pytest.mark.parametrize("group",[1,2,3,6])
def test_group_order(group):
    p = Problem(192,160,128,"bf16","bf16",136,144,168)
    t = Plan(p,2,2,1,1,2,group_m=group,ahead_b=True)
    t.validate()
    for tg in range(t.grid):
        regs = addresses(t,tg,0)
        assert regs["v16"] == (tg//(5*group)*group+tg%group)*32*p.lda*2
        assert regs["v18"] == tg//group%5*32*p.ldb*2
    for bad in (replace(t,group_m=4),replace(t,depth=1)):
        with pytest.raises(ValueError):
            bad.validate()


def test_streaming_b_options():
    p = Problem(256,16384,1024,"fp16","fp16",1024,1024,16384)
    plans = explore(p,7)
    for t in plans:
        t.validate()
    assert any(t.ahead_b and t.group_m == p.m//t.bm for t in plans)
    assert any(1 < t.group_m < p.m//t.bm for t in plans)
    assert any(t.group_m == 1 and not t.ahead_b for t in plans)
    expanded = explore(p,256)
    assert any(t.ahead_b and t.waves_n > 1 and replace(t,ahead_b=False).vgprs <= 256
               for t in expanded)


def test_bf16_pack():
    from S3_asm.dense import _pack
    t = Plan(Problem(32,32,32,"bf16","bf16",32,32,32),2,2,1,1,2)
    # Half-way cases, signed zero, infinities, and two NaN encodings.
    inputs = [0x3f808000,0x3f818000,0x80000000,0xff800000,
              0x7f800001,0xffffffff,0x7f800000,0xbf818001]
    regs = {f"v{32+i}":v for i,v in enumerate(inputs)}
    for line in _pack(t,32):
        op,dst,*args = line.replace(",","").split()
        regs[dst] = {
            "v_bfe_u32": lambda a,b,c: (a>>b)&((1<<c)-1),
            "v_add3_u32": lambda a,b,c: (a+b+c)&0xffffffff,
            "v_cmp_u_f32_e64": lambda a,b: (a&0x7fffffff)>0x7f800000,
            "v_cndmask_b32_e64": lambda a,b,c: b if c else a,
            "v_lshrrev_b32": lambda a,b: b>>a,
            "v_and_or_b32": lambda a,b,c: (a&b)|c,
        }[op](*(regs[x] if x in regs else int(x,0) for x in args))
    assert [regs[f"v{i}"] for i in range(32,36)] == [
        0x3f823f80,0xff808000,0x7fc07fc0,0xbf827f80]


def test_fixed_schedule_is_separate_from_peek():
    from S3_asm.fixed_mode import MODE0, binary
    from asm_opt import depctr
    src = MODE0 + "\ns_endpgm"
    assert parse(src).code[0].dep_mode == 0
    for bad in (src.replace(MODE0,depctr.MODE2), MODE0+"\n"+src, "s_endpgm"):
        with pytest.raises(ValueError):
            parse(bad)
    dump = f"0000 <demo>:\n {MODE0} // 0000: B980081A 00000000\n s_endpgm // 0008: BFB00000"
    binary(dump,"demo")
    with pytest.raises(ValueError,match="SCHED_MODE=2"):
        depctr.binary(dump,"demo")
    with pytest.raises(ValueError,match="SCHED_MODE=0"):
        binary(dump.replace("00000000","00000002"),"demo")


def test_large_streaming_rotation_and_controls():
    p = Problem(256,32768,2048,"fp16","fp16",2056,2048,32776)
    first = explore(p)
    assert first[0].stagger_k and first[2].stagger_k
    for shifted, control in zip(first[::2], first[1::2]):
        assert replace(shifted,stagger_k=0)==control
    assert len({t.stagger_k for t in explore(p,8)})>2
    for t in explore(p,512):
        t.validate()
    for other in (replace(p,ldb=2056), replace(p,k=2016), replace(p,n=1024)):
        assert all(t.stagger_k==0 for t in explore(other,16))


def test_rotating_weight_coverage():
    from S1_design.dense import HW
    p = Problem(128,8192,2048,"fp16","fp16",2048,2048,8192)
    assert HW["gl2_chip"] < 2*p.k*p.n < HW["mall_bytes"]
    expanded = explore(p,16)
    for t in expanded:
        t.validate()
        if t.stagger_k:
            assert replace(t,stagger_k=0) in expanded
    assert expanded[0].stagger_k
    assert any(t.waves_n>1 and t.stagger_k for t in expanded)
    narrow = replace(p,n=2048,k=8192,lda=8192,ldb=8192)
    assert not any(t.stagger_k for t in explore(narrow))
    capacity = HW["wgp"]*HW["simds_per_wgp"]*HW["wave"]
    probes = [t for t in explore(narrow,12) if t.stagger_k]
    assert any(t.grid*t.threads < capacity for t in probes)
    assert any(t.grid*t.threads >= capacity and t.threads == HW["wave"] for t in probes)


@pytest.mark.parametrize("schedule", SCHEDULES)
@pytest.mark.parametrize("depth", [4,8])
@pytest.mark.parametrize("periods", [1,2,3,4])
def test_deep_rcr_queue(schedule,depth,periods):
    k=16*depth*periods
    p=Problem(64,160,k,"fp16","fp32",k+8,k+16,164)
    stagger=16*depth if periods in (2,4) else 0
    t=Plan(p,1,2,1,1,depth,stagger_k=stagger)
    for tg in (0,1,3,4):
        replay_k(t,schedule,tg)
    with pytest.raises(ValueError):
        replace(t,rows=4,cols=4).validate()


@pytest.mark.parametrize("r,c,wm,wn",[(4,4,2,1),(1,2,2,2),(4,1,1,2)])
def test_wave_local_packets(r,c,wm,wn):
    p=Problem(128,256,128,"fp16","fp32",136,144,260)
    t=Plan(p,r,c,wm,wn,1,stagger_k=32,wave_lds=True)
    t.validate()
    direct=replace(t,wave_lds=False)
    for tg in (0,t.grid-1):
        memory={}
        regs=[addresses(t,tg,tid) for tid in range(t.threads)]
        for reg in regs:
            for i in range(r+c):
                at=reg["v10"]+512*i
                assert at%16==0 and at+16<=t.lds and at not in memory
                memory[at]=reg[f"v{16+i}"]
        assert len(memory)*16==t.lds
        for tid,reg in enumerate(regs):
            expect=addresses(direct,tg,tid)
            for i in range(r+c):
                for h in (0,1):
                    at=reg["v11"]+512*i+256*h
                    assert memory[at]==expect[f"v{16+i}"]+16*h
    for bad in (replace(t,relay=True),replace(t,depth=2)):
        with pytest.raises(ValueError):
            bad.validate()
    for schedule in SCHEDULES:
        _,flat=render(t,schedule)
        assert "s_barrier" not in flat
        stages=3 if schedule=="row" and c>1 else 2
        assert flat.count("ds_store_b128")==stages*(r+c)
        assert flat.count("ds_load_b128")==2*stages*(r+c)
        assert flat.count("buffer_load_b128")==stages*(r+c)


def test_extended_rcr_portfolio():
    p=Problem(64,640,768,"bf16","bf16",776,784,648)
    plans=explore(p,32)
    assert explore(p,16)==plans[:16]
    assert any(t.wave_lds for t in plans)
    assert {4,8} <= {t.depth for t in plans}
    assert len(set(plans))==len(plans)
    for t in explore(p,1024):
        t.validate()
        assert t.vgprs<=256


@pytest.mark.parametrize("k,sk",[(16,0),(32,0),(48,0),(64,32),(96,0),(256,128)])
@pytest.mark.parametrize("r,c",[(1,2),(4,4),(2,1)])
def test_wave_lds_pipeline(k,sk,r,c):
    """Replay actual VM and LDS queues across prime, steady and drain."""
    p=Problem(128,256,k,"fp16","fp32",k+8,k,264)
    t=Plan(p,r,c,2,1,1,wave_lds=True,stagger_k=sk)
    program=parse(render(t,"row")[1])
    start=addresses(t,1,0)
    offsets={s:start.get(s,0) for s in ("s4","s6")}
    vm,ds,ready,shared,counts=[],[],{},{},{}
    pc,remaining,issued=0,k//16,0
    while True:
        x=program.code[pc]
        pc+=1
        op=x.op
        text=x.text
        if op=="s_endpgm":
            break
        if op=="s_branch" or (op=="s_cbranch_scc1" and remaining==0):
            pc=program.labels[text.split()[-1]]
        if text.startswith("s_sub_u32 s20,"):
            remaining-=1
        if text.startswith(("s_add_u32 s4,","s_add_u32 s6,")):
            offsets[text.split()[1][:-1]]+=int(text.split()[-1],0)
        if text.startswith(("s_and_b32 s4, s4,","s_and_b32 s6, s6,")):
            offsets[text.split()[1][:-1]]&=int(text.split()[-1],0)
        if op=="buffer_load_b128":
            v=int(re.search(r"v\[(\d+):",text)[1])
            step=offsets["s4" if "s[40:43]" in text else "s6"]
            assert 0<=step<=2*k-32
            assert step==(2*sk+32*(issued//(r+c)))%(2*k)
            vm.append((v,step))
            issued+=1
        if op.startswith("ds_"):
            v=int(re.search(r"v\[(\d+):",text)[1])
            offset=int(text.split("offset:")[1])
            if op=="ds_store_b128":
                assert not any(addr==v for addr,_ in vm)
                assert not any(kind=="read" for kind,_,_ in ds)
                ds.append(("write",offset,ready[v]))
            elif op=="ds_load_b128":
                assert not any(kind=="write" for kind,_,_ in ds)
                ds.append(("read",v,shared[offset//512*512]))
        if text.startswith("s_waitcnt vmcnt"):
            while len(vm)>int(re.search(r"vmcnt\((\d+)\)",text)[1]):
                addr,step=vm.pop(0)
                ready[addr]=step
        if text.startswith("s_waitcnt lgkmcnt"):
            while len(ds)>int(re.search(r"lgkmcnt\((\d+)\)",text)[1]):
                kind,addr,step=ds.pop(0)
                (shared if kind=="write" else ready)[addr]=step
        if op.startswith("v_wmma"):
            d,b,a,_=map(int,re.findall(r"v\[(\d+):",text))
            idx=counts.get(d,0)
            for addr in (a,a+4,b,b+4):
                assert not any(kind=="read" and dest==addr for kind,dest,_ in ds)
                assert ready[addr]==(2*sk+32*idx)%(2*k)
            counts[d]=idx+1
    assert not vm and not ds and issued==(r+c)*k//16
    assert len(counts)==r*c and set(counts.values())=={k//16}


@pytest.mark.parametrize("schedule", ["stream", "refill"])
@pytest.mark.parametrize("rows,cols,k,dt,out,rotation", [
    (1,1,32,"bf16","bf16",0),
    (2,4,96,"fp16","fp32",0),
    (4,2,256,"bf16","fp32",32),
    (4,4,128,"fp16","fp16",64),
])
def test_paired_issue(schedule, rows, cols, k, dt, out, rotation):
    p = Problem(128,192,k,dt,out,k+8,k+16,200)
    t = Plan(p,rows,cols,1,1,2,group_m=2,ahead_b=True,stagger_k=rotation)
    for tg in range(t.grid):
        replay_k(t,schedule,tg)
    assembly = render(t,schedule)[1]
    baseline = render(t,"batch")[1]
    for op in ("v_wmma_", "buffer_load_b128", "buffer_store_b128"):
        assert assembly.count(op) == baseline.count(op)
    with pytest.raises(ValueError):
        render(replace(t,rows=2,cols=2,ahead_b=False),schedule)


@pytest.mark.parametrize("schedule", ["stream", "refill"])
@pytest.mark.skipif(not (LLVM/"clang").exists(), reason="ROCm compiler required")
def test_paired_binary_identity(schedule, tmp_path):
    from S3_asm.dense import _compile
    p = Problem(128,192,256,"bf16","bf16",280,288,200)
    t = Plan(p,4,4,2,1,2,ahead_b=True,stagger_k=32)
    macros, flat = render(t,schedule)
    a = _compile(tmp_path,t,schedule,macros)
    b = _compile(tmp_path,t,schedule+".flat",flat)
    assert a["co_sha256"] == b["co_sha256"]


@pytest.mark.parametrize("m,n,k", [(128,32768,2048), (256,16384,1024)])
def test_rotation_sweep_for_split_controls(m,n,k):
    p = Problem(m,n,k,"fp16","fp16",k,k,n)
    plans = explore(p,64)
    lead = replace(plans[0], stagger_k=0)
    split = [t for t in plans if t.waves_n>1 and t.stagger_k==0
             and replace(t,waves_n=lead.waves_n)==lead]
    assert split
    def offsets(tile):
        return {t.stagger_k for t in plans if replace(t,stagger_k=0)==tile}
    assert len(offsets(lead))>2
    for tile in split:
        assert offsets(tile)==offsets(lead)


@pytest.mark.parametrize("k", [256, 512, 1024, 2048])
def test_optional_odd_strides(k):
    from math import gcd
    from S1_design.dense import HW
    p = Problem(256,32768,k,"fp16","fp32",k+16,k,32776)
    original = explore(p,64)
    unit = 2 * (HW["line_bytes"] // 2)
    previous = original
    for budget in (0, 1, 2, 3, 10**12):
        expanded = explore(p,64,odd_strides=budget)
        assert expanded[:len(previous)] == previous
        expected = list(original)
        for step in list(range(3*unit,k,2*unit))[:budget]:
            for base in original:
                if base.stagger_k == unit:
                    trial = replace(base,stagger_k=step)
                    if trial not in expected:
                        assert gcd(k,step) == unit
                        expected.append(trial)
        assert expanded == expected
        previous = expanded
    if k >= 1024:
        assert any(t.stagger_k == 7*unit for t in expanded)
    for trial in expanded[len(original):]:
        trial.validate()
        if not trial.wave_lds and not trial.relay:
            replay_k(trial,"column",trial.group_m)


def test_invalid_odd_strides(monkeypatch,tmp_path,capsys):
    from S3_asm.dense import main
    for bad in (-1, True, 1.5):
        with pytest.raises(ValueError,match="odd_strides"):
            explore(None,odd_strides=bad)
    monkeypatch.setattr("sys.argv", ["dense","--mnk","128","128","128","--dtype",
                                    "fp16","--out",str(tmp_path),"--odd-strides","-1"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2 and "--odd-strides" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())
