> **已停用 · 2026-12-17**　保留目录及历史材料。禁止按旧说明运行、导入或维护本项目。新增实测统一使用 [gpu_sim_prob](../../gpu_sim_prob/README.md)。

以下为历史记录，原执行指令已失效。

# wmma_issue：gfx1100 WMMA 指令穿插自学

[时钟校准与 coreloop 复现](design_doc/18-clock-domains.md) 给出 12 种 WMMA、独立 VALU 及固定 LDS 窗口的实测基准。旧逐指令预测只输出 ATT tick，当前历史全量回放未通过验收。性能分析先核对单位和适用范围。

面向 Radeon RX 7900 XTX / Navi31（RDNA3、gfx1100、wave32），通过探针 kernel
与 ATT 测量研究 WMMA 发射规则、等待约束和指令穿插。

本项目于 2026-10-14 从多架构 WMMA 合并工程拆出，
位于 `gfx_hw_prob/gfx1100/wmma_issue/`。目录约定见[工程根目录说明](../../README.md)。
代码、资料和已有测量均保留，仅将共用测试限定到 gfx1100，并调整工具默认目标与文档入口。
运行本项目不需要 gfx1250 项目的代码或数据。

```text
wmma_issue/
├── AGENTS.md                         执行约束与自学流程
├── selfstudy/                        gfx1100 代码与 results/ 历史测量
├── tests/                            gfx1100 专属测试与本架构框架回归
├── tools/                            架构复制与产物同步工具
├── knowledge/                        专属 priors.json、SOURCES.md 与研究记录
├── theory/                           理论结论与 claims.json
├── probes/                           已归档的探针源码
├── design_doc/                       通用方法与 gfx1100 移植、诊断、修复文档
└── skills_out/
    ├── skills/wmma-interleave-gfx1100/  已生成的实验性 skill
    └── docs/                           文档输出目录，目前为空
```

架构只在项目外层区分；上述目录内不再创建 `gfx1100/` 子目录。
公共手册与资源登记在 `../knowledge/`，prob 专属配置与资料使用记录在 `knowledge/`。
代码读取配置时固定使用专属文件；解析来源时先查专属目录，再查公共目录。
目录与格式见 [knowledge/README.md](knowledge/README.md)。

## 当前状态

2026-12-16 新增 [WMMA 与 LDS 混合发射和等待探针](design_doc/17-wmma-lds.md)。
RX 7900 XTX 上按 32、128 线程分别实测 19 种窗口，支持离线复算和精确查询。
该补测独立于历史的 queue v3 与完整模型验收。

采集与独立正确性检查已在 RX 7900 XTX / ROCm 7.2 上运行。
2026-12-17 [全量重测](design_doc/21-issue-validation.md) 的逐指令精确命中率为 73.96%，仍低于 90% 验收门槛，保持 **experimental**。旧验收报告的 41.72% 是修复前的数据。
[四 wave 周期与排名](design_doc/20-resource.md) 使用独立的 sclk 查询接口。在本目录运行 `PYTHONPATH=../../..:../../../kernel_gen/gemm python3 -B -m peekperf_regression.clock_study.service --kernel ../../../kernel_gen/gemm/peekperf_regression/history/experiments/four_slot/prefix6.s` 可查看已校准的 coreloop 估计。跨平台先读[迁移检查表](design_doc/19-port-clock-check.md)。
限定 F16 留出实验的 97.81% 命中率不能推广到任意混排。
具体范围见[发射队列修复](design_doc/16-gfx1100-issue-queue-fix.md)、
[理论与实测边界](theory/README.md)及 `selfstudy/results/port_status.json`。

历史采集数值、探针和生成的 skill 保留；诊断报告的来源路径已按当前目录结构整理，哈希仍为历史值。
验收报告记录的是拆分前的环境；测试拆分后，旧测试签名不代表当前项目已通过验证。
拆分迁移当时未运行测试、构建、流水线或 GPU 采集。

## 命令入口

以下供审查后使用，命令在本项目根目录执行：

```bash
cd /home/feifei/repo/ff-rocm-play/gfx1100/hw_prob/wmma_issue/wmma_issue
export PYTHONPATH=$PWD

python3 -B -m selfstudy.analyze wmma_steady
python3 -B -m selfstudy.evaluate --worst 10
python3 -B -m pytest -q -p no:cacheprovider tests/
```

ROCm 默认位置为 `/opt/rocm`，工作目录默认为 `/tmp/selfstudy_gfx1100`。
完整流程与输出隔离要求见 [AGENTS.md](AGENTS.md)，上机入口见
[移植说明](design_doc/13-gfx1100-port.md)。

`tools/sync_skill.py` 从 `selfstudy/results/` 同步到 `skills_out/docs/`，默认目标为 gfx1100。
`python3 tools/new_arch.py gfx1260` 会创建外层独立的 `gfx_hw_prob/gfx1260/wmma_issue/`，
复制代码和工具，测量、priors 与 claims 从空模板开始；不复制原始资料、测试和生成的 skill。
已有目标不会覆盖；新目标发布前需补齐测试，要求见生成的 README。此次未执行脚手架。

通用设计文档保留 gfx1250 的历史方法示例；相关比较链接指向 gfx1250 项目的资料，
本项目的硬件结论以 gfx1100 的理论和测量为准。
