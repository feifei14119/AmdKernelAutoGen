"""Generate the shape inventory for dense decoder inference, without model weights."""

import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Decoder:
    name: str
    hidden: int
    ff: int
    heads: int
    kv_heads: int
    layers: int
    vocab: int
    context: int
    qkv_bias: bool
    parameters: int

    @property
    def dim(self):
        return self.hidden // self.heads

    @property
    def kv(self):
        return self.dim * self.kv_heads

    def validate(self):
        assert self.hidden % self.heads == self.heads % self.kv_heads == self.dim % 2 == 0
        # Tied LM head. Two RMSNorm vectors per block and one final RMSNorm.
        h = self.hidden
        block = h * (2*h + 2*self.kv + 3*self.ff) + 2*h
        block += int(self.qkv_bias) * (h + 2*self.kv)
        assert self.parameters == self.vocab*h + self.layers*block + h


MODELS = (
    Decoder("Qwen/Qwen2.5-0.5B", 896, 4864, 14, 2, 24, 151936, 32768, True, 494032768),
    Decoder("meta-llama/Llama-3.2-1B", 2048, 8192, 32, 8, 16, 128256, 131072, False, 1235814400),
)


def shapes(model, phase, tokens, context):
    h, f, q, d, kv = model.hidden, model.ff, model.heads, model.dim, model.kv

    def gemm(op, m, n, k, *, layout="rcr", lda=None, heads=1, once=False, bias=False,
             alternative="", fp32=False):
        return dict(model=model.name, phase=phase, op=op, m=m, n=n, k=k, layout=layout,
                    lda=lda or k, ldb=k if layout[1] == "c" else n, ldc=n,
                    calls=1 if once else model.layers, batch_count=heads,
                    bias=int(bias), requirement="optional" if alternative else "required",
                    replaces=alternative, fp32=fp32)

    for op, width in (("q_proj", h), ("k_proj", kv), ("v_proj", kv)):
        yield gemm(op, tokens, width, h, bias=model.qkv_bias)
    # Eager matmul before the transpose. RoPE sin/cos are shared across layers.
    yield gemm("rope_freq", d//2, tokens, 1, layout="rrr", once=True, fp32=True)
    # Q is a [B,T,H,D] view transposed to [B,H,T,D]. TensorIterator can
    # canonicalize singleton axes. repeat_kv materializes expanded K and V.
    yield gemm("qk", tokens, context, d, lda=h if tokens > 1 else d, heads=q)
    yield gemm("pv", tokens, d, context, layout="rrr", heads=q)
    yield gemm("o_proj", tokens, h, h)
    yield gemm("gate_proj", tokens, f, h)
    yield gemm("up_proj", tokens, f, h)
    yield gemm("down_proj", tokens, h, f)
    yield gemm("lm_head", tokens, model.vocab, h, once=True)
    yield gemm("qkv_proj", tokens, h + 2*kv, h, bias=model.qkv_bias,
               alternative="q_proj+k_proj+v_proj")
    yield gemm("gate_up_proj", tokens, 2*f, h, alternative="gate_proj+up_proj")
    if tokens > 1:
        yield gemm("lm_head_last", 1, model.vocab, h, once=True, alternative="lm_head")


def rows(prefill=128, decode_kv=128):
    for model in MODELS:
        model.validate()
        if not (1 <= prefill <= model.context and 1 <= decode_kv <= model.context):
            raise ValueError(f"Token count outside context window of {model.name}")
        for phase, tokens, context in (("prefill", prefill, prefill), ("decode", 1, decode_kv)):
            for spec in shapes(model, phase, tokens, context):
                # Tensor dtype and storage do not determine device accumulation.
                fp32 = spec.pop("fp32")
                modes = [("eager_rope", "fp32", "fp32", "forward")] if fp32 else [
                    ("native_bf16", "bf16", "bf16", "forward"),
                    ("cast_fp16", "fp16", "fp16", "forward"),
                    ("bf16_fp32", "bf16", "fp32", "comparison"),
                    ("fp16_fp32", "fp16", "fp32", "comparison"),
                ]
                for mode, dtype, output, purpose in modes:
                    key = "{layout}_{m}x{n}x{k}_ld{lda}x{ldb}x{ldc}".format(**spec)
                    yield dict(problem_id=f"{dtype}_{key}_{output}", **spec, mode=mode,
                               purpose=purpose, dtype=dtype, accumulator="fp32", output=output)


def unique(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["problem_id"]].append(row)
    for name, group in groups.items():
        def values(key):
            return "|".join(dict.fromkeys(row[key] for row in group))

        keys = ("m", "n", "k", "dtype", "layout", "lda", "ldb", "ldc", "accumulator",
                "output", "purpose", "mode")
        assert len({tuple(row[k] for k in keys) for row in group}) == 1
        origins = "|".join(f"{r['model']}@{r['phase']}@{r['op']}@{r['requirement']}" for r in group)
        yield dict(problem_id=name, **{k: group[0][k] for k in keys},
                   requirement="required" if "required" in values("requirement") else "optional",
                   model=values("model"), phase=values("phase"), op=values("op"), origins=origins)


def write(directory, prefill, decode_kv):
    entries = list(rows(prefill, decode_kv))
    problems = list(unique(entries))
    directory.mkdir(parents=True, exist_ok=True)
    for file, table in [("inventory.csv", entries), ("problems.csv", problems)]:
        with (directory / file).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(table[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(table)
        print(file, len(table))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefill", type=int, default=128)
    parser.add_argument("--decode-kv", type=int, default=128, help="Includes the current token")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    write(args.out, args.prefill, args.decode_kv)
