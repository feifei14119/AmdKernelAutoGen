import json
from pathlib import Path
from statistics import median,quantiles

rows=['# gfx1100 单请求推理实测','',
      'RX 7900 XTX，ROCm 7.2，AUTO 自动调频。Batch 1，输入 128 tokens，贪心生成 17 tokens。24 次中位数，括号内为 P25–P75。首 token 包含预填充和选词。解码速度仅统计其后 16 步。详见 [方法与限制](README.md)。','',
      '|模型|引擎|首 token ms ↓|解码 token/s ↑|请求总耗时 ms ↓|17 个 token 与自研相同的轮数|',
      '|---|---|---:|---:|---:|---:|']
def cell(values):
    lo,mid,hi=quantiles(values,n=4,method='inclusive')
    return f'{mid:.2f} ({lo:.2f}–{hi:.2f})'

for model in ['Qwen2.5-0.5B','Llama-3.2-1B-Instruct']:
    for backend,label in [('custom','自研'),('llama','ROCm llama.cpp'),('hf','Transformers SDPA')]:
        path=Path('results')/f'{model}-{backend}.json'
        data=json.loads(path.read_text())
        if backend=='custom':
            ref=data
        assert data['input_ids']==ref['input_ids'] and len(data['samples'])==24
        samples=data['samples']
        correct=sum(x['tokens']==y['tokens'] for x,y in zip(samples,ref['samples']))
        ttft=cell([x['first'] for x in samples])
        speed=cell([16000/x['decode'] for x in samples])
        total=cell([x['total'] for x in samples])
        rows.append(f'|{model}|[{label}]({path})|{ttft}|{speed}|{total}|{correct}/24|')
Path('RESULTS.md').write_text('\n'.join(rows)+'\n')
print('\n'.join(rows))
