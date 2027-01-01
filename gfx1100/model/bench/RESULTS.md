# gfx1100 单请求推理实测

RX 7900 XTX，ROCm 7.2，AUTO 自动调频。Batch 1，输入 128 tokens，贪心生成 17 tokens。24 次中位数，括号内为 P25–P75。首 token 包含预填充和选词。解码速度仅统计其后 16 步。详见 [方法与限制](README.md)。

|模型|引擎|首 token ms ↓|解码 token/s ↑|请求总耗时 ms ↓|17 个 token 与自研相同的轮数|
|---|---|---:|---:|---:|---:|
|Qwen2.5-0.5B|[自研](results/Qwen2.5-0.5B-custom.json)|6.79 (6.78–6.80)|173.98 (173.94–174.04)|98.75 (98.72–98.78)|24/24|
|Qwen2.5-0.5B|[ROCm llama.cpp](results/Qwen2.5-0.5B-llama.json)|7.01 (7.00–7.01)|383.71 (383.30–383.96)|48.70 (48.64–48.75)|24/24|
|Qwen2.5-0.5B|[Transformers SDPA](results/Qwen2.5-0.5B-hf.json)|9.97 (9.95–10.00)|128.04 (127.89–128.14)|134.91 (134.77–135.12)|24/24|
|Llama-3.2-1B-Instruct|[自研](results/Llama-3.2-1B-Instruct-custom.json)|11.28 (11.26–11.30)|112.02 (111.97–112.07)|154.13 (154.04–154.19)|24/24|
|Llama-3.2-1B-Instruct|[ROCm llama.cpp](results/Llama-3.2-1B-Instruct-llama.json)|12.83 (12.77–12.87)|262.05 (262.00–262.30)|73.85 (73.81–73.92)|24/24|
|Llama-3.2-1B-Instruct|[Transformers SDPA](results/Llama-3.2-1B-Instruct-hf.json)|13.55 (13.51–13.58)|92.78 (92.70–92.83)|186.00 (185.88–186.19)|24/24|
