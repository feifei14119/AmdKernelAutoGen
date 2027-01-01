# 08 移植到新架构

> 移植第一步先做[时钟与排名校验](19-port-clock-check.md)。ATT 发射间隔更短的排列可能实际更慢。

以“新架构 gfxNNNN”为例。目标：几天内得到一个逐拍可解释的初版模型，再按偏差迭代。

> 与 gfx1250 同代、指令集大体相同的架构，先走自动流程（[11-new-arch-workflow.md](11-new-arch-workflow.md)：
> `tools/new_arch.py` + `pipeline`）。代码已按目标参数化（特性探测、不可用指令剔除、按特性生成 prologue），
> 多数情况下不需要改代码。本篇用于自动流程跑不通（trace 工具、描述符、全新机制）或 evaluate 精度明显下降时。

## 0. 先回答这些问题（查 ISA 文档 / 试几个小 kernel）

1. 逐指令 trace 怎么拿？时间与 stall 的定义？被追踪粒度（CU/SIMD/wave）？解码库路径？
2. 怎样保证单 wave（LDS 占满、WG 大小、CU mask）？
3. 调度/依赖模式寄存器是什么？哪些依赖有硬件互锁、哪些要软件等待（类似 Mode 2 的 `s_wait_alu`）？
4. WMMA 有哪些类型/形状？每种的操作数宽度？累加器能否原地？
5. VGPR 是否分页（类似 `s_set_vgpr_msb`）？字段布局？
6. 计数器有哪些（dscnt/loadcnt/storecnt/kmcnt/tensorcnt/asynccnt…）？等待指令的写法？
7. 指令编码长度（4/8/12/16 B）？
8. kernel 描述符必需字段（VGPR/SGPR 上限、wave size、LDS 大小、code object 版本）？

## 1. 复制骨架

```bash
python3 tools/new_arch.py gfx1260
cd ../../gfx1260/wmma_issue
```

将示例 gfx1260 换成实际目标。新项目代码在 `selfstudy/`，默认目标已设置；
测量、先验与 claims 从空模板开始，需补充目标资料与测试。已有项目不会被覆盖。

## 2. 逐文件修改

| 文件 | 改什么 | 验收 |
|---|---|---|
| `paths.py` | 默认目标 `DEFAULT_TARGET`、工具链和工作目录 | — |
| `catalog.py` | 寄存器池约定（文件头注释）；每个指令类的渲染（目的轮转、源只读）；计数器；WMMA 表 | 所有类能汇编：`python3 -c "from selfstudy import model; print(model.sizes())"` |
| `kernel.py` | prologue（kernarg 读取、源寄存器初始化、描述符、模式寄存器）；描述符模板（LDS、VGPR 上限、wave size）；fence 用的等待指令 | `study <族> --dry` 能汇编 |
| `capture.py` | `-mcpu`、rocprofv3 参数、trace 文件名与元组格式；发射拍定义（time+stall） | 一个 wmma 用例的 W 间隔稳定、jitter = 0 |
| `runner.cpp` | `--offload-arch` | — |
| `experiments.py` | 指令名；先只保留 wmma、single、phase、pair、stream、special、latency、random | 各族能跑，error 为空 |
| `model.py` | `PARAMS` 清成待测值；`attrs` 前缀规则；`vregs` 页语义；WMMA 表 | evaluate 可运行 |
| `query.py` | `WMMA_ALIAS` | query 能出结果 |
| `replay.py` | 保留 SGPR 集合、描述符/地址改写规则 | 一个真实块能跑 |
| `optimize.py` | `_BAR` 列表（不可跨越的指令）、特殊资源、页语义 | `--check` 对原文件 OK |
| `tests/` | 复制并改期望值 | 全部通过 |

## 3. 测量顺序与里程碑

| 步 | 族 | 里程碑 |
|---|---|---|
| 1 | wmma | 每种 WMMA 的 interval、VALU 槽、valu_free、latency 写进 `PARAMS["wmma"]` |
| 2 | single、phase | 每类指令在窗口里的占用与槽位；单元归类正确 |
| 3 | pair、stream、special | 主要成对下界、队列、MSB/nop/wait 语义 |
| 4 | latency、alulat | 完成延迟；`fit` 第一次 |
| 5 | random（留出） | **初版目标：原有族逐拍 ≥ 90%、random ≥ 75%** |
| 6 | sgpr*、order、fetch、vq | 互锁表、返回顺序、取指 |
| 7 | dep、transdep、transrun | VGPR 依赖（显式寄存器） |
| 8 | storeread*、winbw | 窗口装填 |
| 9 | query `--verify` ×5、真实块 replay | 模型最优上机一致；真实块方案排序可信 |

每一步：`study` → 打印 W 间隔与逐条 c → 写规则 → `evaluate` → 不退步才进下一步。

## 4. 时间估计（gfx1250 的经验）

- 骨架移植与第一族跑通：半天（多数时间在 trace 工具与描述符）。
- 步 1~5：1~2 天。
- 步 6~8：2~3 天（每个新现象：设计族 10 分钟、上机几秒、写规则与验证 1~2 小时）。
- 真实块验证与 optimize 适配：1 天。

## 5. 通用 vs 必须重测

可以直接复用的结论**只有方法**：单因素实验、显式寄存器、延迟兑现、消融法、跨管线间隔约束。
所有数字（槽位、间隔、延迟、互锁距离、队列参数）必须重测；同一架构换 SCHED_MODE、换 WMMA 形状也要重测。

## 6. 下一步方向（gfx1250 尚未做）

- 多 wave（每 CU 2/4 个 WG）：学习端口与带宽争用系数。
- cache miss / 不同地址模式下的访存延迟分布；LDS bank 冲突。
- 每种 WMMA 单独测依赖与装填（目前只有 bf16 16x16x32 有完整依赖/装填数据）。
- 依赖代价的兑现位置（目前 ±3 窗口）。
