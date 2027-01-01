"""Run batch-one prefill and one cached decode with standard PyTorch operators."""
import argparse
from pathlib import Path

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, LlamaConfig

repos = {"Qwen2.5-0.5B": "Qwen", "Llama-3.2-1B": "meta-llama"}
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("name", choices=repos)
parser.add_argument("--device", default="cuda" if torch.cuda.is_available() else "cpu")
group = parser.add_mutually_exclusive_group()
group.add_argument("--weights", help="Local checkpoint directory or Hugging Face ID")
group.add_argument("--random", action="store_true", help="Full Llama architecture smoke test only")
args = parser.parse_args()
device = torch.device(args.device)
dtype = torch.float32 if device.type == "cpu" else torch.bfloat16
torch.manual_seed(42)
torch.set_num_threads(min(8, torch.get_num_threads()))
if args.random:
    if args.name != "Llama-3.2-1B":
        parser.error("--random is for Llama only")
    config = LlamaConfig(
        vocab_size=128256, hidden_size=2048, intermediate_size=8192,
        num_hidden_layers=16, num_attention_heads=32, num_key_value_heads=8,
        max_position_embeddings=131072, tie_word_embeddings=True,
        rms_norm_eps=1e-5, bos_token_id=128000, eos_token_id=128001,
        rope_parameters=dict(rope_type="llama3", rope_theta=500000.0, factor=32.0,
                             high_freq_factor=4.0, low_freq_factor=1.0,
                             original_max_position_embeddings=8192),
    )
    print("Llama-3.2-1B RANDOM weights, architecture check only")
    model = AutoModelForCausalLM.from_config(config, dtype=dtype)
    ids = torch.randint(0, 128000, (1, 128))
else:
    local = Path.home() / "models" / args.name
    source = args.weights or (local if local.is_dir() else f"{repos[args.name]}/{args.name}")
    print("Checkpoint", source, flush=True)
    tokenizer = AutoTokenizer.from_pretrained(source)
    model = AutoModelForCausalLM.from_pretrained(source, dtype=dtype)
    ids = tokenizer("The capital of France is Paris. " * 24,
                    return_tensors="pt").input_ids[:, :128]

model.to(device).eval()
ids = ids.to(device)
print(device, dtype, sum(p.numel() for p in model.parameters()), "parameters")
with torch.inference_mode():
    assert ids.shape == (1, 128)
    result = model(ids, use_cache=True)
    generated = []
    for length in (128, 129):
        if result.past_key_values.get_seq_length() != length or not torch.isfinite(result.logits).all():
            raise RuntimeError(f"Invalid cache or logits at length {length}")
        token = result.logits[:, -1].argmax(-1, keepdim=True)
        generated.append(token.item())
        if length == 128:
            result = model(token, past_key_values=result.past_key_values, use_cache=True)
    print("PASS prefill=128 decode=1 KV=129", generated)
    if not args.random:
        print("Continuation", repr(tokenizer.decode(generated)))
