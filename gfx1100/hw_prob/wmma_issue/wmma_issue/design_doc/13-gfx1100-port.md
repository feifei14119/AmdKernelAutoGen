# gfx1100 本机移植（2026-10-12）

采集、汇编、正确性测试、原始数据分析和工具入口已在 Radeon RX 7900 XTX / ROCm 7.2.0 上运行。
**性能模型尚未通过验收**：当前逐拍一致率约 11%，低于工程要求的 90%。这份移植可用于开展 gfx1100 自学实验，不能作为已标定的优化器使用。

后续的第一至第三批整改、追加数据和当前指标见 [14-framework-hardening.md](14-framework-hardening.md)。本页保留首次移植的实验背景。

## 本机使用

在 `/home/feifei/repo/gfx_hw_prob/gfx1100/wmma_issue` 根目录运行：

```bash
# 查看进度；CPU 汇编检查，不运行 GPU
python3 -B -m selfstudy.pipeline --list
python3 -B -m selfstudy.pipeline --dry

# 独立数值检查：12 个 WMMA 变体，32 个 lane 的全 1 矩阵乘法结果均应为 16
python3 -B -m selfstudy.smoke

# 读取已有测量和验收报告
python3 -B -m selfstudy.analyze wmma_steady
python3 -B -m selfstudy.evaluate --worst 10
python3 -B -m selfstudy.report

# 续跑；按输入签名恢复，已有测量只追加；验收不合格会停止
python3 -B -m selfstudy.pipeline

# gfx1100 的 CPU 回归
python3 -B -m pytest -q -p no:cacheprovider tests/test_selfstudy_gfx1100.py
```

新实验或重测指向副本，避免覆盖既有测量：

```bash
cp -a selfstudy/results /tmp/wmma-gfx1100-results
SELFSTUDY_RESULTS=/tmp/wmma-gfx1100-results \
  python3 -B -m selfstudy.study wmma_steady --force
```

不要同时运行多个 GPU 任务。runner 自动选择可见的 gfx1100，避免误用本机 gfx1036 核显。
工作文件默认在 `/tmp/selfstudy_gfx1100`；LLVM、hipcc、rocprofv3 默认使用 `/opt/rocm`。

## 适配范围

- 独立的 `selfstudy/`、`knowledge/`、`theory/`。
- 六种基础 16×16×16 WMMA：F32←F16/BF16、F16←F16、BF16←BF16、I32←IU8/IU4；默认修饰符和 C=0 共 12 类。
- wave32 的 A/B 半波复制、VGPR 宽度、原生访存与等待指令、64 KiB LDS 和 kernel 描述符。
- LDS 与 SMEM 共享 lgkmcnt；VMEM 读使用 vmcnt，写使用 vscnt；s_waitcnt_depctr 的 ATT 记录不再忽略。
- GLOBAL 的 signed 13-bit offset；无 MSB 分页或 TDM。2026-10-13 更正：SCHED_MODE 存在（hwreg 26），旧探测只是不识别 LLVM 助记名；见 [手册复核与诊断](15-gfx1100-wmma-diagnosis.md)。
- 原生 DS 读写、SGPR 范围和 VOPD 的寄存器依赖；重排输出不生成 MSB 指令。
- query、sim、optimize、replay 的 gfx1100 入口可运行，但性能预测为实验性。replay A/B 是计时工具，不代替实际应用的结果正确性测试。

## 已运行的验证

- `pipeline --dry`：所有当前探针和 hazard kernel 汇编通过。
- `hwcheck`：12/12 可执行。
- `smoke`：12/12 数值正确，参考值来自矩阵定义而不是另一个 GPU kernel。
- 全部可用计时实验族、默认模式 hazard 测试；采集数据在 `selfstudy/results/`。
- 理论检查：7 条汇编结论 confirmed，2 条方法/接口定义 derived。
- 新增 CPU 回归 10/10；全工程回归 66 passed、3 failed。
- query 的硬件复核、optimize 的依赖校验，以及 replay A/B 均跑通。A/B 测试输入未被优化器改变，两份结果均为 38 拍/轮；这是入口验证，没有性能提升结论。

最新用例数、逐族精度和验收结果由 `results/port_status.{json,md}` 自动生成。原始 trace 行保存在 `results/raw/*.json.gz`，探针源码在 `probes/`，生成包在 `skills_out/skills/wmma-interleave-gfx1100/`。

三个全工程测试失败均来自未修改的 gfx1250 测试：

1. `TestTheory.test_claims_valid`：当前 checkout 未包含已登记的 gfx1250 编程手册。
2. `TestTheory.test_assembler_claims_hold`：本机 LLVM 接受 gfx1250 浮点 WMMA 的某个 `neg_lo` 形式，与原测试的 reject 预期不同。
3. `TestClaimTest.test_timing_cases_assemble_and_reset`：本机工具链不接受一部分 gfx1250 claim 探针。

没有为让测试变绿而修改 gfx1250 的代码、理论或历史测量。

## 模型缺口与下一步

短序列的过渡效应非常明显。例如 F32←F16 后插 1 条 VALU，4 个窗口的间隔可为 16、19、35、34 拍，而长序列后段稳定为 19 拍。旧框架固定读取第 1 组，不能直接用来推导 gfx1100 的稳态。

为此新增 `wmma_steady`：16 个窗口，使用最后 4 个间隔和第 12 组读数，保留原 `wmma` 族。FP16/BF16 的默认形式裸 WMMA 间隔约 17 拍，C=0 约 16 拍；这些数值只描述当前探针条件。

gfx1250 的测量数值未用作 gfx1100 模型默认值。尚未标定的依赖、队列、取指等机制关闭；SGPR 窗口间距混有 WMMA 停顿，不再直接误当作 SGPR 延迟。仅替换间隔和槽位无法解释 gfx1100 的停顿位置，当前模型因此明显失准。

完整模型移植还需要：构造独立的 SGPR/VALU 流对照；确定 WMMA 与 VALU 的前后端排队和延迟兑现规则；核对逐条 trace 的时序；再用完整训练集和留出的 120 个随机混排用例验证。达到逐拍 ≥90% 后，才能把生成包称为已标定的排布 skill。
