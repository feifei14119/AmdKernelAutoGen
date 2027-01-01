import torch
from transformers import AutoModelForCausalLM
from gpu import MODELS, Model, Path

torch.set_num_threads(6)
with torch.inference_mode():
    for name in MODELS:
        model = Model()
        model.load(name)
        ids = model.tok.encode('The capital of France is').ids
        ref = AutoModelForCausalLM.from_pretrained(Path.home()/'models'/model.name,
                                                   dtype=torch.float32).eval()
        for pos in (0,len(ids)):
            scores = model.step(ids if not pos else ids[-1:],pos)
            gold = ref(torch.tensor([ids])).logits[0,-1]
            sim = torch.cosine_similarity(scores,gold,dim=0).item()
            print(model.name,pos,sim,scores.argmax().item(),gold.argmax().item(),flush=True)
            assert sim>0.99
            ids.append(scores.argmax().item())
        model.close()
        del ref
