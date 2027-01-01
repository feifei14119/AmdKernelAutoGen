# 第一至第三批工程整改（2026-10-12）

本次按“正确性修复 → 验收与数据追溯 → gfx1100 校准”实施。没有执行第四批的公共架构抽取、拟合性能优化或大规模代码合并。gfx1250/gfx1100 仍为独立架构包。

## 第一批：确定性错误

- 修正 gfx1250 SGPR 范围和 VOPD 寄存器依赖；两架构补充 EXEC/M0 隐式资源约束。未知指令语义、带返回语义风险的 atomic 等保守作为重排屏障。校验结果不宣称形式化等价证明。
- 评估按 `(family, case)` 保留用例。评分异常保留可评分测量行数、记作失败；有测量却没有预测的指令不能被跳过。
- trace 统计保留原始循环编号，以主流指令形状筛选；仅对原本相邻的有效循环计算周期。保留丢弃原因、有效比例、逐次循环时间线、逐行范围和 wave 身份。少于三次有效循环、没有连续样本或丢弃比例超过 20% 时数据无效。
- 汇编探测区分逐行拒绝和 LLVM 整体失败；通用 fatal error、信号退出等不再被当作指令可用。

回归反例包括：交换 SGPR 地址生产者与 load、交换 VOPD 与结果消费者、跨 EXEC/M0 写入移动向量指令、评分异常分母丢失、缺失循环导致 10 周期变 20 周期，以及 LLVM fatal 错误。

## 第二批：执行状态、验收和存储

- `evaluate --check` 对空数据、采集失败、评分异常或 ALL row exact < 90% 返回非零。
- `acceptance.py` 汇总计划/可用/排除/缺失/无效/旧版/过期数据、硬件检查、hazard 对照、gfx1100 数值检查和当前源码/环境的测试凭据。任一要求未满足，状态为 experimental。
- pipeline 的 `done` 仅表示执行历史；新状态与输入签名另存。输入变化会使后续状态失效。直接从 patterns/skill 开始也不能绕过打包检查。`--experimental` 允许生成明确标记的开发产物。
- 新 timing 数据带运行编号、完整 Case 定义及其渲染签名、工具链/设备环境、源码/汇编/code object 哈希，归档至 `results/runs/<run_id>/`。ATT 工作目录每次运行独立，后续采集还会记录实际选择的 CU、SIMD、workgroups、launches 和命令。
- 结果写入使用文件锁、临时文件、fsync 和原子替换；合并写入不会丢失其他新增用例；底层存储同样执行已有记录保护。GPU 启动入口使用同一进程间锁。
- 旧记录没有被补造来源信息，仍可用于历史分析，但会阻止 validated 发布。历史 target profile 可用于离线复现；GPU 采集必须先 `target --force` 获得当前环境签名。已签名但环境不同的 profile 会被拒绝。

测试分层：

```bash
# 本机软件回归；明确跳过三个需要原 gfx1250 资料/工具链的检查
python3 -B -m pytest -q -p no:cacheprovider tests/

# 严格环境检查；本机仍存在手册缺失和原 LLVM 行为不匹配
python3 -B -m pytest -q -p no:cacheprovider tests/ --run-environment-checks

# 验收时运行目标架构测试，始终带严格环境检查开关
python3 -B -m selfstudy.acceptance --run-tests --experimental
```

跳过环境检查不等于发布验收通过。测试凭据记录命令及源码/测试/工具链签名。

## 第三批：独立测量与有范围的模型

追加 826 个计时用例，全部采集成功：

- `calibration_v2`：466 个用例，移除 WMMA 窗口干扰；含 8/16/32 条独立指令序列、等待指令空载对照、单次/批量 wait-release 测量、SGPR 相关/不相关对照。
- `wmma_convergence_v2`：360 个用例，12 个 WMMA 类 × VALU 数量 0/1/2/4/8 × 8/16/32 个窗口 × 2 次重复。

`steady.py` 检查稳定尾部，不再把固定 group 1 或 group 12 当作稳态。常量 WMMA 间隔与稳定的 item 发射偏移分别检查。

测量识别出 28/35 个稳定发射间隔、53/57 个可重复 wait-release 观测值、60/60 组跨长度/重复一致的 WMMA 吞吐配置。其余参数保留未确定状态。wait-release 是观测定义，不直接宣称等同于内部执行延迟。

完整模型新增了有明确范围的独立指令发射间隔约束，并用独立 wait-release 探针提出参数候选。候选只能在训练族选择；评分异常、任一实验族 row exact 下降超过 1 个百分点、或没有增加命中行数时拒绝。随机族只在候选选择后评估。

对同一批原有 5,164 个用例、131,115 行：

| 指标/实验族 | 修改前 | 修改后 |
|---|---:|---:|
| ALL row exact | 11.12% | 11.46% |
| stream | 75.49% | 87.21% |
| latency | 56.49% | 61.66% |
| alulat | 49.59% | 56.47% |
| pair | 36.62% | 41.48% |
| random 留出集 | 7.47% | 7.47% |

新增数据计入后的 ALL 指标与该表分母不同，见 `results/acceptance.json`。完整混排模型仍明显低于 90%，不能作为已标定优化器使用。

### 单独的稳态吞吐模型

`throughput.py` 对重复的“同一种 WMMA + 独立 v_add_f32”序列使用：

```
gap(0) = bare
gap(k>0) = bare + k × valu_service + mixed_overhead
```

参数来自新增收敛探针的 0/1/2/4/8 个 VALU。未用于推导的历史长探针 3/5/6/7/10/12/16 个 VALU，共 84 个组合，稳态间隔 84/84 命中。接口限制在已测的 0..16 范围。

```bash
python3 -B -m selfstudy.calibration
python3 -B -m selfstudy.throughput --report
python3 -B -m selfstudy.throughput wmma_f32_16x16x16_f16 --valu 6
# 24 ATT cycles，受以下实验范围约束
```

该结果预测稳态吞吐，不预测逐条瞬态发射位置，不覆盖依赖 VALU、任意 opcode、Wave64 或单 wave 独占硬件条件。

### 尚未排除的实验因素

单工作组 ATT 对照两次未捕获 wave（第二次使用 CU mask）；常规批量采集正常。用户选择先完成第三批并保留此限制，因此停止了该对照的 GPU 重试。

当前校准仍来自默认批量工作组发射，多 wave 争用尚未排除。不能把上述间隔直接解释成独占 SIMD 的固有延迟。相关尝试和限制记录于 `results/isolation_status_v2.json`。gfx1100 runner 的 `SELFSTUDY_CU_MASK` 是可选排查入口，没有改变默认运行配置。

## 结果与复现

- `selfstudy/results/model_revision_v2.json`：候选取舍、每族前后结果、前后参数。
- `selfstudy/results/calibration_v2.json`：观测、对照、识别前提与未确定项。
- `selfstudy/results/steady_throughput.json`：稳态公式及留出组合结果。
- `selfstudy/results/acceptance.json`：严格验收原因和覆盖率。
- `tests/test_framework_regressions.py`：不需要 GPU 的框架反例测试。

新数据全部使用新名称追加。实施前的原始计时文件及 hardware/hazard/claim 原始结果经 SHA-256 比较未改变。生成 skill 通过源码生成器更新，不手工修改生成副本；未通过门槛的产物标记 experimental。
