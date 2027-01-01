# Peek Perf 交付后回归

本目录仅供修改代码后的复现与诊断。设计、搜索和验收不读取这里的源码、排名、排布或数据。所有命令从 GEMM 根运行。先确认独占 GPU，按 [GEMM 验收约定](../AGENTS.md) 在同一工作点串行执行。

```bash
python3 -B workflow.py algorithm &&
python3 -B workflow.py online fresh --gpu -- --mode peek-perf --waves-per-tg 4 &&
python3 -B workflow.py online verify &&
python3 -B -m peekperf_regression
```

最后一条命令只读已发布交付，校验后写入本地 `out/latest.md`、`out/records.json` 和最佳快照。仅复核现有结果时单独执行最后一条，不算新复现。低于固定参考或可比历史最高时返回 1，先查外窗、A/A、工作点、覆盖和首次分歧，不得改协议或把历史答案传回搜索。缺证据或协议不匹配时也会报错，不能据此判定回退。

- [固定报告](pinned/index.html) 来自提交 4a99f10 的完整 Web 快照。对应 [固定参考](pinned/reference.json) 118.325 TFLOPS 和 [逐设计汇总](pinned/summary.json)。保存原始报告内的历史路径，下载用相对链接。
- [已确认最高记录](pinned/best.json) 为默认 gpu_sim 正式冷启动 118.538 TFLOPS。仅比较相同范围下的主循环标称值。外窗单列。
- [指令预排布](history/periodic_validation.md)、[反馈消融](history/causal_validation.md)、[测量协议](history/protocol_crossover.md) 保留实验及失败历史。长预热数据只用于离线解释。
- [机器码交叉复核](diagnostics/README.md) 另需本地原始批次的 audit 与 CO。归档网页无法替代这些证据。消融仅对显式开启在线反馈的已核验批次运行 `python3 -B peekperf_regression/trace_ablation.py 批次目录 新输出目录`。

## 最高纪录

自主 Online Peek Perf 成功发布后，若本目录可用，工作流在写锁内调用独立进程 `python3 -B -m peekperf_regression --snapshot-only`。该命令也可在当前交付仍完整时单独重试。显式计划、外部实验、非冷启动或未通过稳定性门槛的成绩不晋升。以 scope 和 search_protocol 分组，与固定记录、本地账本和已保存纪录对照。用未四舍五入的主循环标称 TFLOPS 严格比较，持平不新增。首次为现有最高批次补档时排除本批自身。

每项纪录独立保存在 `records/<dtype>_<M>_<N>_<K>_<TFLOPS>/`。默认保留三位小数，同名时使用完整精度区分。目录在临时位置生成后整体发布，不覆盖原纪录。示例见 [118.538 TFLOPS 完整网页](records/fp16_1152_512_320_118.538/report/index.html#result)。

- `record.json` 保存批号、协议、工作点、指标、配置摘要与候选身份。report 可以单独浏览并运行胜者 Host。
- `audit-manifest.json` 与 `positions.json.gz` 用于核查首轮位置及全程覆盖，旧批次无须留在 S5。固定参考的位置证据在 pinned。
- `evidence.tar.gz` 只保存在本机，包含完整 online 批次、该次 hardware 交付（排除无关 history）及可用的预排布副本。包含设计、基准、搜索轮次、采样、审计和原始轨迹。需要迁移时连同该压缩包复制整个目录。仅克隆 Git 不含大体积原始证据。
- `sha256.json` 记录逐文件摘要，含本地压缩包。先核对摘要，再解压至独立空目录。保留历史文件内的路径和批号，不能将其直接当成新任务的活动断点。

## 历史复核

[工作流验收记录](history/workflow.md)和[实验数据](history/experiments/)保留原测量口径。[时钟实验](clock_study/)仅回放或采集专用样本。以下命令只进行 CPU 回放。

```bash
export PYTHONPATH=.:../..:S1_design
python3 -B -m pytest -q peekperf_regression/test/test_clocks.py peekperf_regression/test/test_resources.py
python3 -B -m peekperf_regression.clock_study.clock_model --lds | cmp - peekperf_regression/clock_study/results/lds_clock_model_v1.json
```

CPU 回放可从 GEMM 根目录执行 `python3 -B peekperf_regression/replay_contention.py RUN`。RUN 需包含原始 evidence.json 和关联文件。默认快照和硬件模型按脚本位置解析。
