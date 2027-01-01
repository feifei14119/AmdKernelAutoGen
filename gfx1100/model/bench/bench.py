"""Run one model/backend per process. All times are host-observed milliseconds."""
import ctypes as C
import json
import sys
import time
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'engine'))
backend,name = sys.argv[1:]
folder = Path.home()/'models'/name
steps = 16
if backend=='custom':
    from gpu import Model, call, I
    model = Model()
    model.load(name.removesuffix('-Instruct'))
    model.decode_graph(2)
    status = I()
    def run(ids):
        model.setup(ids,0)
        model.forward(128)
        for i in range(steps+1):
            if i:
                call('GraphLaunch',model.graphs[2],model.stream)
            call('StreamSynchronize',model.stream)
            call('Memcpy',C.byref(status),model.state,4,2)
            if status.value:
                raise RuntimeError(status.value)
            if i==0:
                first=time.perf_counter_ns()
        result=(I*(5+steps))()
        call('Memcpy',result,model.state,C.sizeof(result),2)
        return first,result[4:]
elif backend=='hf':
    sys.path.insert(0,str(ROOT/'transformers/src'))
    import torch,transformers
    assert torch.version.hip and 'gfx1100' in torch.cuda.get_device_properties(0).gcnArchName
    torch.set_num_threads(4)
    torch.set_grad_enabled(False)
    model=transformers.AutoModelForCausalLM.from_pretrained(
        folder,dtype=torch.bfloat16,attn_implementation='sdpa').eval().to('cuda')
    print(torch.__version__,transformers.__file__,torch.cuda.get_device_name())
    def run(ids):
        x=torch.tensor([ids],device='cuda')
        output=[]
        cache=None
        for i in range(steps+1):
            result=model(x,past_key_values=cache,use_cache=True,logits_to_keep=1)
            cache=result.past_key_values
            x=result.logits[:,-1].argmax(-1,keepdim=True)
            output.append(x.item())
            if i==0:
                first=time.perf_counter_ns()
        return first,output
elif backend=='llama':
    lib=C.CDLL(str(ROOT/'build/bin/adapter.so'))
    if lib.init(bytes(ROOT/(name+'.gguf'))):
        raise RuntimeError('llama.cpp GPU initialization failed')
    def run(ids):
        output=[]
        for i in range(steps+1):
            token=lib.step((C.c_int*len(ids))(*ids),len(ids))
            if token<0:
                raise RuntimeError('decode failed')
            if i==0:
                first=time.perf_counter_ns()
            output.append(token)
            ids=[token]
        return first,output
else:
    raise ValueError(backend)

from tokenizers import Tokenizer
time.sleep(.005)
tok=Tokenizer.from_file(str(folder/'tokenizer.json'))
ids=tok.encode('The capital of France is Paris. '*24).ids[:128]
assert len(ids)==128
samples=[]
# 8 complete requests = 136 model dispatches, no inter-request delays.
for i in range(8+24):
    start=time.perf_counter_ns()
    first,tokens=run(ids)
    end=time.perf_counter_ns()
    assert len(tokens)==steps+1
    if i>=8:
        samples.append(dict(first=(first-start)/1e6,decode=(end-first)/1e6,
                            total=(end-start)/1e6,tokens=tokens))
record=dict(model=name,backend=backend,steps=steps,input_ids=ids,samples=samples)
path=ROOT/'results'/f'{name}-{backend}.json'
path.parent.mkdir(exist_ok=True)
path.write_text(json.dumps(record,indent=2)+'\n')
print(name,backend,median(s['first'] for s in samples),
      steps*1000/median(s['decode'] for s in samples),tokens,flush=True)
if backend=='custom':
    model.close()
