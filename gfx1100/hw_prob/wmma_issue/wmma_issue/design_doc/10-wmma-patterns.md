# 10 WMMA 排布图样：全部变体的自学与导出

目标：**只用自己生成的探针**，把目标架构上每一种 WMMA/SWMMAC 的排布规律学全，导出一份其他工具
（排布器、auto tuning、静态检查）**仅凭它就能静态分析**怎样穿插指令的 knowledge。不处理用户的
源程序 / .s / .co；上下游文件由其他工具负责。

```
isa.py ──► hwcheck.py ──► catalog（全部可执行类）──► wmma / alulat / wmmawin / wmmamix 族（ATT 时序）
                                         └────────► hazard.py（正确性，回读输出）
wmmafit.py（逐类导出间隔/槽位/容量/切换） + fit.py（写入 knowledge.json） ──► patterns.py ──► wmma_patterns.{json,md}
```

## 1. 发现全部指令形式（`isa.py`）

- 从 LLVM 的 AMDGPU 指令表（`llvm-mc` 可接受的助记符）枚举全部 `v_wmma_*` / `v_swmmac_*`，
  再用 `llvm-mc` 逐个试汇编，二分出每个操作数的寄存器宽度（D/A/B/C/index/scale）与可接受的修饰符
  （`matrix_a_fmt/matrix_b_fmt`、`matrix_a_reuse/matrix_b_reuse`、内联 C 常数、SGPR scale）。
- 结果 `results/wmma_forms.json`；`render(form, d, a, b, c)` 给出任意寄存器基址的文本。
- 类名 = 去掉 `v_` 的 opcode + 修饰符标签（`__fp4_fp4`、`__reuse`、`__c0`、`__sscale`）。
  `catalog.wmma_text(name, d, a, b, c)` / `wmma_widths(name)` 是其他模块唯一的入口。

## 2. 汇编器接受 ≠ 硬件执行（`hwcheck.py`）

每个形式生成一个只含该指令的小 kernel 上机执行一次（`HSA_COREDUMP_PATTERN=/dev/null` 抑制 core 文件）。
gfx1250 上 11 个 swmmac x32 / iu4 opcode 汇编通过但运行时 ILLEGAL_INSTRUCTION，它们不进入 catalog，
在图样里单独列为“硬件不执行”。**任何新目标都要先跑这一步**，否则后续探针整批崩溃。

## 3. 时序族

| 族 | 用例 | 导出（`wmmafit.py`） |
|---|---|---|
| `wmma` | 每类：裸 W 串、k 条 VALU / trans / SALU、累加链与周期 p=2/3/4 | `derive`：interval、valu_slots、valu_ext、valu_free、overflow、trans_c、salu_c、acc_chain |
| `alulat` | W → `s_wait_alu va_vdst(0)` → 消费者 | latency、wait_gap |
| `wmmawin` | 每个**窗口组代表** × 每类非 VALU 指令 X：`ww_{W}__{X}_{k}`（k=1,2,4,8 条 X）、`_v{s}_{k}`（先占满 s 个 VALU 槽再放 k 条 X）、`_1_v{s}`（X 放在 VALU 之前） | `derive_window`：容量、8 条时每条的 c、每多一条的代价、槽满后 +k、放在 VALU 前的代价 |
| `wmmamix` | 每对组代表 a、b 交替：`mx_{a}__{b}_v0`（裸）、`_vs`（前一窗口 VALU 槽占满） | `derive_mix`：a→b、b→a 的间隔（裸 / 槽满） |

- **窗口组**（`wmmafit.window_key/groups`）：interval、valu_slots、trans_c、salu_c 都相同的类归一组，
  取最短类名为代表。129 类归成 13 组，wmmawin/wmmamix 只测代表，规模从 O(类²) 降到 O(组²)。
- `valu_free` 从最大 k 用例的尾部重新求：连续 ≥3 条每拍一发的起点，且不超过 base+4，避免把偶发间隙当自由区。
- 独立的 `WMMA_LD_SCALE` 会和下一条指令合并编码（objdump 条数对不上），所以它不作为 X 测；
  scale 前缀的效应从 scale 类本身和 wmmamix 中得到。

### 3.1 学到的结构性规律（自动归纳，进入 patterns 的 switch_rules）

- 切换 X→Y：多数组 **gap = interval(X)**（前一条决定）；进入 f32x4 时 **gap = valu_free(X)**。
- **scale WMMA = 对应非 scale 类，最后一个 VALU 槽被前缀占用**。前缀像一条 VALU 发在前一条 WMMA 的窗口里：
  前一窗口为空时 X→scale = interval(X)−1；前一窗口 VALU 槽占满时 = valu_free(X)；scale→X = 9（以前缀为基准）。
- ATT 中 scale WMMA 的发射拍是前缀的发射拍，WMMA 本体在 c=1；cycle 约定统一以前缀为基准。

## 4. 正确性探针（`hazard.py`）

ATT 只给时序，不给“对不对”。hazard 族用 runner 回读输出（`SELFSTUDY_DUMP=FILE` 把整个输出 buffer 写盘）：

- 每个块 = 初始化 → 生产者 → k 条填充 → 消费者 → 存两个结果 DWORD。另有 ref（生产者后
  `s_wait_alu 0` + 长 `s_nop`，一定正确）与 stale（去掉生产者，或 WAW/WAR 时把写放到前面）。
- 测试：`d_valu0/N`（D→VALU）、`waw_d`、`war_a/b`、`da/db/dc`（D→下一条 A/B/C）、`va/vb/vc`、
  `vs/ss`（scale VGPR/SGPR）、`vi/vi1`（sparse index 两个 DWORD）。
- 填充 4 种：`v_nop`、独立 `v_add_f32`、`v_exp_f32`（trans）、`s_nop 0`；k ∈ {0..8,10,12,16,24}。
- **灵敏度**：只有 ref ≠ stale 的测试才有意义。单一数据会因舍入让某些测试“看不出差别”，所以每个块
  用 3 套寄存器数据各跑一遍（uniform：全部 A/B 相同；varied：每个 VGPR 不同；bytes：每个字节不同，
  用于 8 位 sparse index 的选择），只合并灵敏的数据集，取最保守的结论。WAW 用极小值 `TINY`，
  否则大值被 A×B+D 覆盖后看不出。
- 每个 kernel 跑 3 次；在 SCHED_MODE=2 与启动默认值（读回为 0）下各测一遍。k 的判定：
  ok / flaky / stale / other；min_safe = 从它起所有更大的 k 都 ok 的最小 k。
- 结论（gfx1250）：D→B/C、VALU→A/B/C/scale/index、WAR 全部硬件联锁；D→VALU、D→A、WAW 需要按类
  而定的独立 VALU 条数（1~10）；trans 至少和 VALU 一样“值钱”；`s_nop` 按时间计，不能按条数替代 VALU；
  两种模式结果一致，仅 32x16 f4 族在边界上有 1~2 条的抖动（取较大值）。
  `swmmac_bf16f32` 的 D 最后一个 DWORD 在所有数据下都不变，记为“不可测”（无约束）。

## 5. 写入模型与导出

- `fit.py learn_wmma`：把 `derive` 的结果写进每个类的 `PARAMS["wmma"]`（含组名、ld_scale 标记），
  wmmamix 写进 `PARAMS["wmma_switch"]["组a|组b"]`；`--update` 在现有 knowledge 上增量更新。
- `model.py`：不同组之间用切换间隔；VALU 越过间隔后置 `w_overflow`，下一条 W ≥ last_w + valu_free；
  scale 类的前缀落在前一窗口的 VALU 槽或 valu_free；累加链只在同组、且源与上一条 D 重叠时生效。
- `patterns.py`（只用 CPU）导出 `results/wmma_patterns.json`（schema `wmma-patterns/1`）与中文文档：
  静态分析步骤、硬件不执行的 opcode、逐类参数表、每组的 ASCII 窗口图与非 VALU 容量表、
  组间切换矩阵（裸 / 槽满）与自动归纳的公式、依赖安全距离（按组的保守值 + 按类的精确值）。
- `tools/sync_skill.py` 把两份文件分发到 skill 的 `references/` 和 `skills_out/docs/`。

## 6. 新目标上的步骤

```bash
python3 -m selfstudy.isa                      # 形式
python3 -m selfstudy.hwcheck                  # 哪些能执行
python3 -m selfstudy.study wmma alulat        # 每类时序（一次一个族）
python3 -m selfstudy.study wmmawin wmmamix    # 窗口容量与切换（依赖上一步的分组）
python3 -m selfstudy.hazard --force           # 正确性（约 4 分钟）
python3 -m selfstudy.fit --no-descent --update
python3 -m selfstudy.patterns
python3 -m selfstudy.probes                  # 归档全部探针源码（只用 CPU + LLVM）
python3 tools/sync_skill.py
```

单个探针排查：`python3 -m selfstudy.study --cases 用例名[,用例名] --no-save`
（自动找到所属族，只跑这几个用例并打印逐条发射拍，不改 raw）。

## 7. 探针源码归档（`probes.py`）

`probes/<族>.tar.gz` 存着每个族全部探针 kernel 的 `.s`（共 26 组、约 890 个 kernel、压缩后约 9 MB），
`index.json` 记录每个 kernel 文件包含哪些用例 / 类。归档由代码确定性地重新生成（tar/gzip 的时间戳固定为 0），
`--check` 发现代码与归档不一致时返回非 0，`--assemble` 把每个 kernel 用 clang 汇编一遍。

与实际上机源码的关系（与工作目录中保留的 253 个上机 kernel 逐个比对）：

- 逐用例的代码与上机时相同。`study` 只跑缺结果的用例，所以原始 kernel 的分组、名字可能不同；
  带 `align` 的用例同样经过 `capture._align_cases` 补 `s_nop 0`。
- wmma、alulat、latency、wmmawin、wmmamix、hazard 等近期测量的族逐字节一致。
- sgpr*、single、pair、phase、special、stream、random、fetch、order、vq 测于 prologue 增加
  `s_mov_b64 s[96:97], s[10:11]`（SGPR 数 104→106）之前，归档比上机版本多这一条一次性 prologue 指令，
  循环体与被测指令一致。重测这些族即可完全对齐。

评估：`evaluate` 中 wmma 族逐拍准确 96.5%，wmmamix 87.2%，wmmawin 85.7%（残差来自通用的 vmem/TDM 队列行为，
不是 WMMA 规则）；全部族 exact 85.0%（9029 个用例）。
