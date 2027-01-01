"""Check archived QK/PV kernels against FP32 GQA across tile boundaries."""
import ctypes as C
import torch
from gpu import Model, MODELS, P, I, call


def upload(ptr, tensor):
    call('Memcpy', ptr, P(tensor.data_ptr()), tensor.numel()*2, 1)


def check(model, length, m):
    heads, kv = model.h//64, model.u//64
    q = torch.randn(m,heads,64,dtype=torch.bfloat16)
    k,v = torch.randn(2,kv,512,64,dtype=torch.bfloat16)
    kc,vc = model.cache[0]
    upload(model.q,q)
    upload(kc,k)
    upload(vc,v)
    model.setup([1],length-m)
    model.attention(m,(length+127)//128,kc,vc)
    call('StreamSynchronize',model.stream)
    flags = (I*4)()
    call('Memcpy',flags,model.flag,16,2)
    assert not any(flags)
    out = torch.empty_like(q)
    call('Memcpy',P(out.data_ptr()),model.z,out.numel()*2,2)
    keys,values = [x[:,:length].float().repeat_interleave(heads//kv,0) for x in (k,v)]
    ref = torch.nn.functional.scaled_dot_product_attention(
        q.float().transpose(0,1),keys,values,is_causal=m>1).transpose(0,1)
    sim = torch.cosine_similarity(out.float().flatten(),ref.flatten(),dim=0)
    print(model.name,m,length,sim.item(),flush=True)
    assert sim>0.999


if __name__=='__main__':
    torch.manual_seed(12)
    torch.set_num_threads(4)
    for name in MODELS:
        model = Model()
        try:
            model.load(name)
            check(model,128,128)
            for length in (2,127,128,129,256,257,384,385,512):
                check(model,length,1)
        finally:
            model.close()
