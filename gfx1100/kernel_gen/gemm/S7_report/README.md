# GEMM 报告生成

已有可发布的 Online 批次时，在 GEMM 根目录执行 `python3 -B workflow.py online report`。发布成功后打开本目录的 `out/index.html`，通过 `#design`、`#result`、`#bench` 定位页面。 · [页面要求](AGENTS.md)

## 调用与证据

`workflow.py online report` 由 [Online](../workflow/online.py) 取得写锁并通过 [S5 审计](../S5_isaOpt/diagnostics/online_report.py) 核验正式机器包。根据 `S5_isaOpt/out/hardware/manifest.json` 的 batch 找到 `S5_isaOpt/out/online/<batch>/`。应同时保留机器包和整个批次，单独的网页副本可浏览但不能作为重建输入。

[发布器](../workflow/stage_outputs.py) 在临时目录调用 [build](report_web.py)。[data.py](data.py) 核对批次、胜者和候选身份，[delivery.py](delivery.py) 导出资源。模板由 Python 内嵌，浏览器无需服务器、网络或安装依赖。发布前还原导出符号核对原始 ASM 字节，写入 .generated，成功后替换带生成标记的 out。失败保留旧报告。

| 输入 | 用途 |
|---|---|
| baseline/design/plan.json | validation_order、候选问题与 frozen_ir、资源估算、profile、model_reference |
| baseline/design/plan*.pipeline.html | 首项使用 plan.pipeline.html，其余按 symbol 选图 |
| baseline/candidates/&lt;symbol&gt;/ | verification/flat.json 的编译资源以及胜者 HIP、结构化与 Flat ASM |
| search/summary.json、各设计 .final.json | 主循环 tested、同频段资格、独立确认 |
| search/core-freeze.json、search/writeback.json | 主循环冻结摘要、写回筛选与实测、独立整核事件时间 |
| search/checkpoint.json、各轮回执 | [S4 回放](../S4_preSchedule/stage.py)核验摘要，取同批预排布源码和搜索时长 |
| hardware/summary.json、wmma.json、recommended.s | 胜者、主循环指标、最终汇编及资源元数据 |
| hardware/intervals.json | 可用时校验各设计胜者，周期明细只保留在审计端 |
| search/winner.att.json、同批原始 ATT、hardware 的 TTrace 和 WMMA 页面及数据 | 核对内核名和代码对象摘要，交付原始轨迹及解码结果 |

S5 负责确认、排名和证据复核。S6 负责独立对照，S7 不参与择优。[offline.py](offline.py) 为离线包及基准交接包提供摘要。传统分步实验使用 [workflow/experiment.py](../workflow/experiment.py)，版本安装与索引由 [result_portal.py](../workflow/result_portal.py) 管理。

## 指标口径

- WMMA 等效占比取 wmma.json 的 overall.percent，口径为 ideal_sclk 除以实测 cycles。主循环标称吞吐取 summary.json 中的 rate，设计达成率取 design_percent。算力百分比均按各自 TFLOPS 除以 model_reference.compute_Tops 计算。标称值不等于实时吞吐。
- 顶部绿色摘要沿用 S5 插桩整核计时。两阶段批次按最终写回 ID 在 kernel_ids 定位，汇集独立整核复核 kernel_panels 对应 samples 的 envelope_ns，取 HIP Event 中位数。写回阶段的单独窗口不参与整核计算。旧包依原协议使用写回或主循环确认的派发事件。Peek Perf 的不同候选可能有不同的 M、N、K，运算量、逻辑字节数和理论峰值均取实际胜者的 model_reference。包含插桩及事件开销。显示 μs 时除以 1000。整核 TFLOPS 为 useful_ops / ns / 1000。缺少事件样本时整核和带宽留空，禁止用 outer_ns 或主循环周期替代。下方独立配对测量不改变 S5 确认指标。
- 有效 GB/s 为 logical_bytes / ns，按 A、B 各读一次，C 写一次。除以 dram_GBs 得到带宽占比。该值不包含缓存重复请求，不能解释为物理显存流量。
- 主循环真机候选数取 search/summary.json 的 tested。搜索秒数累计非预排布轮次的 stage_seconds，旧记录回退到轮内 elapsed，可能不含轮前准备。排除预排布和独立确认。写回单列去重后生成量、gpu_sim 预算剪枝数、实际上机候选数、阶段总时长和最终采用结果。写回窗口比较最后一次矩阵运算排空后至 VS 排空的块中位数，串行 A/A 不计为新候选。

## PyTorch 整核对照

正式交付通过验收后，从 GEMM 根目录使用同一 gfx1100 运行以下命令。补测只编译硬件包中的无插桩最终 ASM，调用 [S0 的原生 PyTorch 实现](../S0_algorithm/report/pytorch.py)，不执行搜索。环境需要支持 GPU 上的 FP32 输出、HIP Graph 和 ROCm 编译器。

```bash
python3 -B workflow.py online verify
HIP_VISIBLE_DEVICES=0 python3 -B -m S6_bench.pytorch.measure_pair
python3 -B workflow.py online report
```

第二条命令也可在 ROCm PyTorch 容器内执行。根据实际 GPU 设置设备序号。

```bash
mkdir -p S6_bench/out
docker run --rm --device=/dev/kfd --device=/dev/dri \
  --group-add "$(getent group render | cut -d: -f3)" --user "$(id -u):$(id -g)" \
  -e HOME=/tmp -e HIP_VISIBLE_DEVICES=0 -v "$PWD:/gemm:ro" \
  -v "$PWD/S6_bench/out:/gemm/S6_bench/out" -w /gemm --entrypoint python3 \
  rocm/pytorch:rocm7.2.4_ubuntu24.04_py3.12_pytorch_release_2.9.1 -B -m S6_bench.pytorch.measure_pair
```

- 从胜者读取 MNK、类型、布局、LD、发射参数。预分配输出，两侧先在同一逻辑输入上与 CPU FP64 全量核对。若有预洗牌，只在计时外准备 ASM 打包副本。
- 同设备、同进程、同流分别捕获一整环 HIP Graph。输入环数量为 `2 + floor(192 MiB / 单份 A、B 逻辑字节数)`。按 ASM、PyTorch、PyTorch、ASM 顺序重复三组。每批 AUTO，准备输入前等 5 ms，按至少 128 次的最少完整环预热，再用 HIP Event 测一整环。不计建图及输入准备，含图回放开销。整核时间取六批每次 GEMM 均摊时间的中位数，带宽按相同逻辑字节数折算。自动调频会带来波动，结果仅作交付对照。
- 原始数据在 `S6_bench/out/<batch>/pytorch-pair.json`，网页内嵌各批样本。缺测、接口不兼容、验证失败或批次、程序摘要不匹配时显示原因。仅重建网页时可直接使用本批有效记录。对照不会写入 S5 或变更主循环性能回归判定。

## 输出约定

- assets 下每个入队 ID 只含 pipeline.html。baseline 只含胜者的 HIP、结构化 ASM、Flat ASM 和可用的 prescheduled.s。
- 独立目录按 `<dtype>gemm_<M>_<N>_<K>` 命名。按 A、B 顺序为预洗牌侧追加 `_ASF`、`_BSF`。只放一份最终 .s、完整 host.cpp 及可执行 run.sh。保留 S3 内核名中的布局和打包标记，仅去除末尾 16 位十六进制哈希并同步修改导出符号及调用参数。脚本使用 ROCm 编译，执行 --verify。
- ttrace 只保留一套 ttrace.html、ttrace.json、wmma.html、wmma.json 和同批 winner-att-* 的全部内容，保持原始目录层级，供 VS Code 插件加载。返回链接指向 ../index.html#result。正式 out 不含历史批次、轮次清单或编译缓存。

## 验收命令

从 GEMM 根目录运行。渲染测试使用 Node.js 执行页面内嵌脚本。

```bash
export PYTHONPATH=.:../..:S1_design
python3 -B -m pytest -q S6_bench/pytorch S7_report/test test/test_stage_layout.py
python3 -B workflow.py online verify
python3 -B workflow.py online report
(cd S7_report/out && node ../test/render.cjs)
```

在浏览器打开 index.html，切换设计并查看 result 和 bench。核对 .generated 和正式 manifest 的批号，确认可移动目录中的每个链接和脚本。性能复核与网页重建分开执行。

## 外部 GEMM 对照

在 GEMM 根目录，先核对 [S6 外部对照适用范围](../S6_bench/external/README.md)。已存在匹配记录时只运行最后两步。

```bash
bash S6_bench/external/run.sh
python3 -B workflow.py online report
(cd S7_report/out && node ../test/render.cjs)
```

S7 读取 `S6_bench/out/<batch>/external.json`，核对最终 ASM、问题参数、启动配置、逻辑字节数和测试源码摘要，按轮次检查三方交错的 36 条正有限耗时。每个实现取 12 轮中位数。有效带宽以逻辑字节除以纳秒计算。保留三方各自的样本、版本和独立 ASM 基准。CSV 仅供追溯，不单独作为网页输入。
