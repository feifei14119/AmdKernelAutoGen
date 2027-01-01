"""Independent Mode 2 service measurements, without application inputs."""
import hashlib
import itertools
import lzma
from pathlib import Path
from statistics import median
import subprocess

from .common import CORE, sha, require
from .operand_layout import generate, ISA, ROOT

BF = ISA.replace('_f16', '_bf16')
SOURCE = Path(__file__).with_suffix('.hip')
COUNTS = (64, 128, 256, 512, 1024)
# A repeated-source factorial, chain pressure and independent rotating sources.
PANEL = [(4,16,8,24+b,48+c,1,1) for b,c in itertools.product(range(4),repeat=2)]
PANEL += [(n,16,8,24,48,1,1) for n in (1,2,8)]
PANEL += [(8,16,8,32+b,64+c,2,2) for b,c in itertools.product(range(4), repeat=2)]


def source(waves):
    require(waves in (1,2,4), "one wave per SIMD at most")
    text = generate(PANEL*2, waves)
    split = text.index(f".Lbody{len(PANEL)}_%=:")
    split = text.rindex('asm volatile(',0,split)
    return text[:split]+text[split:].replace(ISA,BF).replace('0x3c003c00','0x3f803f80')


def analyze(lines, waves):
    lines=iter(lines)
    arch,pci,w,count=next(lines).split()
    require(arch=='gfx1100' and int(w)==waves and int(count)==2*len(PANEL),'device or panel')
    width=48*waves
    size=width*int(count)
    data={}
    for line in lines:
        n,rep,*v=map(int,line.split())
        require((n,rep) not in data and len(v)==2*size and not any(v[size:])
                and min(v[:size])>0 and max(v[:size])<(1<<19),'corrupt matrix sample')
        data[n,rep]=[median(max(v[i:i+waves]) for i in range(j,j+width,waves))
                     for j in range(0,size,width)]
    require(set(data)==set(itertools.product(COUNTS,range(7))),'missing lengths')
    rows=[]
    for i,(chains,length,a,b,c,left,right) in enumerate(PANEL*2):
        slopes,errors=[],[]
        for rep in range(1,7):
            lo,hi=data[64,rep][i],data[1024,rep][i]
            slope=(hi-lo)/960
            require(slope>0,'invalid slope')
            slopes.append(slope)
            errors.extend(abs(data[n,rep][i]-lo-(n-64)*slope)/(n*slope)
                          for n in COUNTS[1:-1])
        cost=median(slopes)
        rows.append(dict(isa=ISA if i<len(PANEL) else BF, chains=chains,
                         bases=[a,b,c], rotating=left>1, service=cost,
                         spread=(max(slopes)-min(slopes))/cost, residual=max(errors),
                         stable=max(errors)<=.02 and max(slopes)-min(slopes)<=cost*.02))
    return dict(schema='matrix-service/1', status='diagnostic_only', pci=pci, arch=arch,
                waves=waves, mode=2, tg=48, counts=list(COUNTS), rows=rows,
                source_sha256=sha(SOURCE), generated_sha256=hashlib.sha256(source(waves).encode()).hexdigest())


def collect(directory,waves):
    inc=directory/'loops.inc'
    inc.write_text(source(waves))
    exe=directory/'matrix_service'
    subprocess.run([CORE/'bin/hipcc','-O3','--offload-arch=gfx1100','-I',directory,
                    SOURCE,'-o',exe],check=True)
    raw=directory/'matrix.txt.xz'
    with lzma.open(raw,'xt') as f:
        f.write(subprocess.check_output([exe],text=True))
    with lzma.open(raw,'rt') as f:
        return dict(analyze(f,waves),raw_sha256=sha(raw),binary_sha256=sha(exe))


def replay(directory):
    import json
    raw=directory/'matrix.txt.xz'
    summary=directory/'matrix_service.json'
    manifest=json.loads((directory/'manifest.json').read_text())
    require(manifest['kind']=='matrix_service' and manifest['files'][summary.name]==sha(summary)
            and manifest['sources'][SOURCE.name]==sha(SOURCE),'service identity')
    record=json.loads(summary.read_text())
    require(sha(raw)==record['raw_sha256'],'matrix raw digest')
    with lzma.open(raw,'rt') as f:
        expected=analyze(f,record['waves'])
    require(record==dict(expected,raw_sha256=sha(raw),binary_sha256=record['binary_sha256']),
            'service replay drift')
    return record


def reference(isa,waves,base=ROOT/'baseline/matrix_service'):
    """Compare fixed-source and rotating-source saturation, never fit an application."""
    require(isa in (ISA,BF) and waves in (1,2,4),'unsupported matrix reference')
    values=[]
    for policy in ('auto','standard'):
        folder=base/f'{policy}{waves}'
        panel=replay(folder)
        require(panel['waves']==waves,'wrong wave count')
        costs=[]
        for rotate in (False,True):
            group=[x for x in panel['rows'] if x['isa']==isa and x['rotating']==rotate
                   and x['chains']==(8 if rotate else 4)]
            require(len(group)==16 and all(x['stable'] for x in group),'unstable layout panel')
            costs.append(min(x['service'] for x in group))
        values.append(dict(policy=policy,pci=panel['pci'],fixed_min=costs[0],
                           rotating_min=costs[1],raw_sha256=panel['raw_sha256']))
    costs=[x[k] for x in values for k in ('fixed_min','rotating_min')]
    require(len({x['pci'] for x in values})==1 and max(costs)<=1.01*min(costs),
            'matrix reference disagreement')
    return dict(isa=isa,waves=waves,arch='gfx1100',mode=2,unit='SCLK/instruction/wave',
                service=median(x['fixed_min'] for x in values),sources=values,
                status='diagnostic_only')
