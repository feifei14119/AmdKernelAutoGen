import json
from pathlib import Path
from tokenizers import Tokenizer

MODELS = {'Qwen2.5-0.5B': (896, 128, 4864, 24, 151936),
          'Llama-3.2-1B': (2048, 512, 8192, 16, 128256)}


class Base:
    def checkpoint(self, name):
        folder = Path.home()/'models'/name
        if not folder.exists() and name.startswith('Llama'):
            folder = folder.with_name(name+'-Instruct')
        self.name = folder.name
        self.tok = Tokenizer.from_file(str(folder/'tokenizer.json'))
        eos = json.loads((folder/'config.json').read_text())['eos_token_id']
        self.stop = eos if isinstance(eos,list) else [eos]
        return folder

    def generate(self, text, limit):
        if self.name.endswith('Instruct'):
            text = ('<|start_header_id|>user<|end_header_id|>\n\n'+text+
                    '<|eot_id|><|start_header_id|>assistant<|end_header_id|>\n\n')
        ids = self.tok.encode(text).ids
        if not 1<=len(ids)<=128 or not 1<=limit<=384:
            raise ValueError(f'输入含模板共 {len(ids)} tokens，须为 1–128，输出须为 1–384')
        output = self.decode(ids,limit)
        return dict(text=self.tok.decode(output),tokens=len(output),model=self.name,ids=output)


class Golden(Base):
    def load(self, name):
        import torch
        from transformers import AutoModelForCausalLM
        torch.set_num_threads(6)
        self.model = AutoModelForCausalLM.from_pretrained(
            self.checkpoint(name), dtype=torch.float32, device_map=None,
            attn_implementation='eager').cpu().eval()

    def close(self):
        self.model = None

    def decode(self, ids, limit):
        import torch
        output = []
        cache = None
        with torch.inference_mode():
            for _ in range(limit):
                result = self.model(torch.tensor([ids],device='cpu'),
                                    past_key_values=cache,use_cache=True)
                cache = result.past_key_values
                scores = result.logits[0,-1]
                if not scores.isfinite().all():
                    raise RuntimeError('Nonfinite CPU logits')
                token = scores.argmax().item()
                if token in self.stop:
                    break
                output.append(token)
                ids = [token]
        return output


def create(backend):
    if backend=='cpu':
        return Golden()
    if backend=='gpu':
        from gpu import Model
        return Model()
    raise ValueError('未知后端')
