import ctypes as C
import csv
from backend import Base, MODELS
import subprocess
import tempfile
from pathlib import Path
from functools import partial

import torch
from safetensors import safe_open


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT.parent / 'mlop/gemm'
hip = C.CDLL('/opt/rocm/lib/libamdhip64.so')
P = C.c_void_p
I = C.c_int


def call(name, *args):
    status = getattr(hip, 'hip'+name)(*args)
    if status:
        raise RuntimeError(f'HIP {name}: {status}')


def launch(stream, fn, grid, threads, *args):
    values = [I(x) if isinstance(x, int) else x for x in args]
    params = (P*len(values))(*(C.addressof(x) for x in values))
    call('ModuleLaunchKernel', fn, grid, 1, 1, threads, 1, 1, 0, stream, params, None)


class Model(Base):
    def __init__(self):
        self.stream = P()
        self.graphs = {}
        call('StreamCreate', C.byref(self.stream))
        self.buffers = []
        self.modules = []
        self.ops = {}
        self.gemms = {}

    def close(self):
        call('DeviceSynchronize')
        for graph in self.graphs.values():
            call('GraphExecDestroy',graph)
        self.graphs.clear()
        if self.stream:
            call('StreamDestroy', self.stream)
            self.stream = P()
        while self.modules:
            call('ModuleUnload', self.modules.pop())
        while self.buffers:
            call('Free', self.buffers.pop())

    def buf(self, count):
        ptr = P()
        call('Malloc', C.byref(ptr), C.c_size_t(count*2))
        self.buffers.append(ptr)
        return ptr

    def module(self, path):
        handle = P()
        call('ModuleLoad', C.byref(handle), bytes(path))
        self.modules.append(handle)
        return handle

    def function(self, module, name):
        fn = P()
        call('ModuleGetFunction', C.byref(fn), module, name.encode())
        return fn

    def compile(self, name, tmp):
        run = partial(subprocess.run, check=True)
        rocm = '/opt/rocm/'
        co = tmp/'ops.co'
        run([rocm+'bin/hipcc', '--genco', '--offload-arch=gfx1100',
             ROOT/name/'op/model.hip', '-o', co])
        mod = self.module(co)
        for op in 'embed norm prepare probabilities merge_heads gate add select_token'.split():
            self.ops[op] = partial(launch,self.stream, self.function(mod, op))
        h,u,f,v = self.h,self.u,self.f,self.v
        with (ARCHIVE/'kernels.csv').open() as stream:
            index = {r['problem_id']:r for r in csv.DictReader(stream)}
        for m in (128,1):
            specs = [(n,k,'rcr',k,k) for n,k in [(h,h),(u,h),(f,h),(h,f),(v,h)]]
            specs.extend([(128,64,'rcr',h if m==128 else 64,64),
                          (64,128,'rrr',128,64)])
            for n,k,layout,lda,ldb in specs:
                output = "fp32" if k==64 or n in (64,v) else "bf16"
                row = index[f'bf16_{layout}_{m}x{n}x{k}_ld{lda}x{ldb}x{n}_{output}']
                folder = ARCHIVE/row['directory']
                asm = folder/row['assembly']
                line = next(x for x in (folder/'run.sh').read_text().splitlines()
                            if x.startswith('"$build/host"'))
                grid,threads = map(int,line.split()[-2:])
                obj = tmp/'kernel.o'
                co = tmp/f'{m}-{n}-{k}.co'
                run([rocm+'llvm/bin/clang','-target','amdgcn-amd-amdhsa','-mcpu=gfx1100',
                     '-c',asm,'-o',obj])
                run([rocm+'llvm/bin/ld.lld','-shared',obj,'-o',co])
                fn = self.function(self.module(co),asm.stem)
                self.gemms[m,n,k] = partial(launch,self.stream,fn,grid,threads)

    def load(self, name):
        self.h,self.u,self.f,self.layers,self.v = MODELS[name]
        h,u,f = self.h,self.u,self.f
        folder = self.checkpoint(name)
        if len(self.stop)>3:
            raise ValueError('Expected at most three EOS tokens')
        with tempfile.TemporaryDirectory() as tmp:
            self.compile(name,Path(tmp))
        self.w = {}
        with safe_open(folder/'model.safetensors',framework='pt') as data:
            def weight(key,shape):
                tensor = data.get_tensor('model.'+key)
                if tuple(tensor.shape)!=shape or tensor.dtype!=torch.bfloat16:
                    raise ValueError(key)
                ptr = self.buf(tensor.numel())
                call('Memcpy',ptr,P(tensor.data_ptr()),C.c_size_t(tensor.numel()*2),1)
                self.w[key] = ptr
            weight('embed_tokens.weight',(self.v,h))
            weight('norm.weight',(h,))
            for i in range(self.layers):
                p = f'layers.{i}.'
                for key in ['input_layernorm','post_attention_layernorm']:
                    weight(p+key+'.weight',(h,))
                for key,n,k in [('q',h,h),('k',u,h),('v',u,h),('o',h,h),
                                ('gate',f,h),('up',f,h),('down',h,f)]:
                    prefix = p+('self_attn.' if len(key)==1 else 'mlp.')+key+'_proj.'
                    weight(prefix+'weight',(n,k))
                    if key in ('q','k','v') and h==896:
                        weight(prefix+'bias',(n,))
        self.cache = [(self.buf(512*u),self.buf(512*u)) for _ in range(self.layers)]
        self.x,self.y,self.z,self.q = [self.buf(128*h) for _ in range(4)]
        self.a,self.b = self.buf(128*f),self.buf(128*f)
        self.ids,self.flag,self.logits = self.buf(256),self.buf(8),self.buf(256*self.v)

        self.state = self.buf(2*(384+4))
        self.scores = self.buf(2*128*128*(h//64))
        self.probs = self.buf(128*128*(h//64))
        self.parts = self.buf(2*128*h)
        for pair in self.cache:
            for ptr in pair:
                call('Memset',ptr,0,512*u*2)

    def decode_graph(self, blocks):
        if blocks in self.graphs:
            return self.graphs[blocks]
        graph = P()
        captured = P()
        call('StreamBeginCapture', self.stream, 0)
        try:
            self.forward(1,blocks)
        finally:
            call('StreamEndCapture', self.stream, C.byref(captured))
        try:
            call('GraphInstantiate', C.byref(graph), captured, None, None, C.c_size_t(0))
        finally:
            call('GraphDestroy', captured)
        self.graphs[blocks] = graph
        return graph

    def setup(self, ids, pos):
        m = 1 if pos else 128
        if not 0<len(ids)<=m or pos+m>512 or min(ids)<0 or max(ids)>=self.v:
            raise ValueError('输入长度或 token ID 超出范围')
        host = (I*m)(*ids)
        call('Memcpy',self.ids,host,4*m,1)
        call('Memset',self.flag,0,16)
        state = (I*4)(0,pos,len(ids),0)
        call('Memcpy',self.state,state,16,1)

    def attention(self, m, blocks, kc, vc):
        # Prefill has one tile. Decode has 1–4 tiles depending on visible KV.
        heads = self.h//64
        group = self.h//self.u
        lda = self.h if m==128 else 64

        def offset(ptr, elements):
            return P(ptr.value+2*elements)

        tiles = []
        for head in range(heads):
            query = offset(self.q,head*64)
            for b in range(blocks):
                kv = (head//group*512+b*128)*64
                tile = (head*blocks+b)*m
                scores = offset(self.scores,tile*256)
                self.gemms[m,128,64](query,offset(kc,kv),scores,m,128,64,
                                      lda,64,128,self.flag)
                tiles.append((offset(self.probs,tile*128),offset(vc,kv),offset(self.parts,tile*128)))
        threads = 128 if blocks==1 else 256 if blocks==2 else 512
        self.ops['probabilities'](heads*m,threads,self.scores,self.probs,m,blocks,self.state)
        for scores,values,parts in tiles:
            self.gemms[m,64,128](scores,values,parts,m,64,128,128,64,64,self.flag)
        self.ops['merge_heads'](heads*m,64,self.z,self.parts,m,blocks,heads)

    def forward(self, m, blocks=1):
        pos = self.state
        h,u,f = self.h,self.u,self.f
        x,y,z,q,a,b = self.x,self.y,self.z,self.q,self.a,self.b
        w,op = self.w,self.ops

        def gemm(dst,src,key,n,k):
            self.gemms[m,n,k](src,w[key+'.weight'],dst,m,n,k,k,k,n,self.flag)

        op['embed'](m*h//64,64,x,w['embed_tokens.weight'],self.ids,h)
        for i,(kc,vc) in enumerate(self.cache):
            p = f'layers.{i}.'
            op['norm'](m,256,y,x,w[p+'input_layernorm.weight'],h)
            for key,width,dst in [('q',h,q),('k',u,kc),('v',u,vc)]:
                path = p+'self_attn.'+key+'_proj'
                gemm(z,y,path,width,h)
                op['prepare'](m*width//64,64,dst,z,w.get(path+'.bias',P()),
                              width,pos,int(key!='v'),int(key!='q'))
            self.attention(m,blocks,kc,vc)
            gemm(y,z,p+'self_attn.o_proj',h,h)
            op['add'](m*h//64,64,x,y)
            op['norm'](m,256,y,x,w[p+'post_attention_layernorm.weight'],h)
            gemm(a,y,p+'mlp.gate_proj',f,h)
            gemm(b,y,p+'mlp.up_proj',f,h)
            op['gate'](m*f//64,64,a,b)
            gemm(z,a,p+'mlp.down_proj',h,f)
            op['add'](m*h//64,64,x,z)
        op['norm'](m,256,y,x,w['norm.weight'],h)
        gemm(self.logits,y,'embed_tokens',self.v,h)
        eos = self.stop + [-1]*(3-len(self.stop))
        op['select_token'](1,256,self.logits,self.v,self.ids,self.state,self.flag,*eos)

    def step(self, ids, pos):
        """Diagnostic only: read logits for comparison against FP32."""
        self.setup(ids,pos)
        self.forward(1 if pos else 128, pos//128+1)
        call('StreamSynchronize',self.stream)
        flags = (I*4)()
        call('Memcpy',flags,self.flag,16,2)
        if any(flags):
            raise RuntimeError('B128 guard rejected address')
        logits = torch.empty(self.v,dtype=torch.float32)
        call('Memcpy',P(logits.data_ptr()),P(self.logits.value+4*self.v*(len(ids)-1)),4*self.v,2)
        if not logits.isfinite().all():
            raise RuntimeError('Nonfinite logits')
        return logits.float()

    def decode(self, ids, limit):
        self.setup(ids,0)
        self.forward(128)
        status = I()
        for i in range(limit):
            if i:
                blocks = (len(ids)+i-1)//128+1
                call('GraphLaunch', self.decode_graph(blocks), self.stream)
            call('StreamSynchronize',self.stream)
            call('Memcpy',C.byref(status),self.state,4,2)
            if status.value==1:
                break
            if status.value:
                raise RuntimeError('Nonfinite logits' if status.value==2 else 'B128 guard rejected address')
        result = (I*(4+limit))()
        call('Memcpy',result,self.state,C.sizeof(result),2)
        return result[4:4+result[3]]
