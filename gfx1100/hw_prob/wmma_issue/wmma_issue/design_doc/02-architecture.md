# 02 系统架构与数据格式

## 1. 模块与职责

| 层 | 文件 | 职责 | 架构相关度 |
|---|---|---|---|
| 环境 | `paths.py` | 结果目录、工作目录、ROCm/LLVM 位置；raw 读写（gzip JSON） | 低 |
| 指令 | `catalog.py` | 指令类：名字、家族、渲染函数、完成计数器；寄存器池约定 | **高**（ISA） |
| 探针 | `kernel.py` | `Case` → 一个循环；prologue/epilogue；kernel 描述符 | **高**（ABI、模式寄存器） |
| 采集 | `capture.py`、`runner.cpp` | 汇编、链接、rocprofv3 ATT、trace → 每条发射拍 | 中（工具链、trace 格式） |
| 实验 | `experiments.py`、`study.py` | 实验族（`FAMILIES`）；分批上机，增量保存 | 中（具体指令名） |
| 读数 | `analyze.py` | 读 raw、取稳态组、stream 发射序列 | 低 |
| 模型 | `model.py` | `attrs()` 把指令归类；`simulate()` 逐条贪心；`PARAMS` 默认参数 | **高**（规则） |
| 学习 | `fit.py`、`evaluate.py` | 读表 + 坐标下降 → knowledge.json；逐族逐拍评估 | 低 |
| 应用 | `query.py`、`sim.py`、`optimize.py`、`replay.py` | 一袋指令搜索；汇编分析；等价重排与校验；真实块上机 | 中（汇编解析、寄存器语义） |
| WMMA 全变体 | `isa.py`、`hwcheck.py` | 用 llvm-mc 发现全部 WMMA/SWMMAC 形式；逐条上机判定硬件是否执行 | **高**（ISA） |
| WMMA 正确性 | `hazard.py` | 回读输出测依赖的安全距离（不用 ATT） | 中 |
| 探针归档 | `probes.py` | 按 study/hazard/hwcheck 的分批重新生成全部探针 kernel 源码 → `../probes/<族>.tar.gz` + `index.json`；`--check` 核对、`--assemble` 全部汇编 | 低 |
| WMMA 图样 | `wmmafit.py`、`patterns.py` | 逐类/逐组导出间隔、槽位、窗口容量、切换；生成 `wmma_patterns.{json,md}` | 低 |

依赖方向：`paths ← catalog ← kernel ← capture ← study/replay`；`model ← fit/evaluate/query/sim/optimize`；
`model` 只依赖 `catalog` 与 `paths`，不依赖采集，所以只用 CPU 就能跑全部分析。

## 2. 数据流

```
experiments.FAMILIES[fam]() -> [Case]
   study.run_family: 每 24 个 Case 一个 kernel
      kernel.build(name, cases) -> Kernel(lines: [Line])
      capture.assemble -> .co ; capture.capture_retry -> ATT ui 目录
      capture.timelines -> 每 case 的 positions ; capture.case_view -> rows
   paths.save_raw(fam, {case: result})  ->  results/raw/<fam>.json.gz   （增量：已成功的不重跑）
fit.main: analyze.load(...) -> PARAMS 修改 -> results/knowledge.json {"params": {...}}
model.load_params(): PARAMS 深拷贝，再用 knowledge.json 的 params 逐键覆盖
model.predict_case(result) -> (pred, meas, rows)   evaluate / tests 使用
```

## 3. 数据格式

### 3.1 `Case`（`kernel.py`）

| 字段 | 含义 |
|---|---|
| `name` | 用例名，全族唯一；前缀表示子类（如 `dpw_add_23_n8`） |
| `groups` | `[[item, ...], ...]`：每个被测 W 之后的指令；item 是目录类名或 `"!原始汇编"` |
| `wmma` | 本用例的 WMMA 类 |
| `warmup` | 被测组之前的 W 数（让 WMMA 流水进入稳态），默认 2 |
| `sentinel` | 末尾再放一条 W，测最后一组把下一条 W 推后多少 |
| `stream` | 不含 WMMA 的用例：只有 item 序列 |
| `pre` / `setup` | 第一条被测 W 之前的 item / 循环外只执行一次的原始行（寄存器初始化） |
| `iters` | 循环轮数，默认 12 |
| `acc_period` | 第 k 条 W 用累加器块 k % period（1 = D→C 依赖链） |
| `align` / `pad` | 循环入口地址 mod 64 / 入口前补的 `s_nop 0` 数（取指实验） |
| `fence` | 回边前对 body 用到的每个计数器 `s_wait_<cnt> 0`；真实块 replay 用 `--no-fence` 关掉 |
| `vgprs` | 用例需要的 VGPR 数（kernel 取各用例最大值） |
| `meta` | 任意字典：实验自变量，分析时按它分组 |

### 3.2 `Line`（`kernel.py`）

每条发出的行：`text`、`case`、`role`、`group`、`item`、`cls`。`role` 取值：
`pro` `epi`（kernel 头尾）、`ctrl`（循环控制）、`label`、`pad`、`warm`、`pre`、`W`、`item`、
`sentinel`、`fence`、`branch`。trace 解析靠它把地址映射回“哪个用例的第几组第几条”。

### 3.3 raw 结果（`results/raw/<族>.json.gz`）

```json
{ "<case>": {
    "meta": {...}, "wmma": "...", "groups": [[...]], "stream": null, "pre": [],
    "iters": 9, "jitter": 0, "iter_cycles": 96, "error": null,
    "w_issue": [0, 8, 16, ...], "w_gaps": [8, 8, ...],
    "rows": [ {"line": 123, "text": "v_add_f32 v128, v40, v41", "role": "item", "group": 1, "item": 0,
               "cls": "v_add_f32", "issue": 10, "stall": 0, "c": 2, "addr": 1234}, ... ] } }
```

- `issue`：相对第一条被测 W 的发射拍（多轮中位数）；无 ATT token 的指令（`s_set_vgpr_msb`、
  `s_wait_alu`）为 `null`。
- `c`：相对最近一条 W 的拍数（W 自身为 `null`）。
- `jitter`：所有位置 max−min 的最大值，> 0 说明有非确定成分。
- `error`：非空表示该用例没测到（study 会重跑）。

### 3.4 knowledge.json

`{"params": {键: 值}}`，键与 `model.PARAMS` 顶层键相同，**逐键整体覆盖**。新加的 PARAMS 键
如果 knowledge.json 里没有就用默认值，所以加规则不需要立刻重新拟合。`sizes.json` 是每个目录类的编码字节数
（首次用到时汇编一次自动生成），供取指模型使用。

### 3.5 replay / optimize 的输入

LLVM 语法汇编片段，允许 `llvm-objdump -d` 原样输出：`/* v[...] */` 物理寄存器注释、
`// 地址: 编码字` 注释、标签都可以保留。replay 对汇编器不接受的行用编码字以 `.long` 发出。

## 4. 架构相关 vs 通用

移植时需要重写或重测的：`catalog.py`（指令与寄存器池）、`kernel.py`（prologue、描述符、模式寄存器、
LDS 大小）、`model.py` 的 `PARAMS` 与 `attrs()`、`capture.py` 的工具链参数、`replay.py` 的保留 SGPR 与
描述符改写、`optimize.py` / `model.vregs` 的寄存器页语义（若新架构没有 MSB 分页则简化）。
通用、可直接复用的：study/analyze/fit/evaluate 的框架、query 的搜索、optimize 的依赖图与校验框架、
simulate 的约束组合方式。
