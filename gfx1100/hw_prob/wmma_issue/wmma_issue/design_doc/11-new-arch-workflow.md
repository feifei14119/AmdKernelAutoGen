# 11. 新架构完整使用流程

> 移植第一步先做[时钟与排名校验](19-port-clock-check.md)。ATT 发射间隔更短的排列可能实际更慢。

每个架构使用独立的 `gfx_hw_prob/<gfx>/wmma_issue/` 项目。下文目录相对于对应项目根目录，
`selfstudy/`、`theory/`、`probes/`、`skills_out/docs/` 内不再嵌套架构目录。
公共资料放在 `../knowledge/`，专属配置与研究记录放在 `knowledge/`。
本文中的 gfx1250 数值保留为方法示例，gfx1100 当前状态见本项目 README 与设计文档 13–16。

目标：拿到一个新芯片架构（如 gfx1260 / gfx1240）后，只做“放先验 → 理论推导 → 一键自学 → 拷走 skill”，
其他工程的 Agent 读 skill 就能对“一组 WMMA + 一组其他指令”静态给出多组穿插候选，再上机挑选。
整个流程可以交给 Agent 执行：执行手册见 [AGENTS.md](../AGENTS.md)，理论阶段的设计见 [12](12-agent-runbook.md)。

```
../knowledge/ + knowledge/ ① 公共资料 + 专属配置、图表（专属 SOURCES.md 登记研究与分发规则）
        │
python3 tools/new_arch.py <arch>
cd ../../<arch>/wmma_issue
theory/             ①' 理论：Agent 读资料写主题文档与 claims.json（theory extract / check）
python3 -m selfstudy.pipeline --dry     ② 无 GPU：全部探针能汇编
python3 -m selfstudy.pipeline           ② 目标 GPU：测量 → 学习 → 对账（verify）→ 生成
        │
skills_out/skills/wmma-interleave-<arch>/      ③ 产出的 skill（自包含）
        │  cp -r
其他工程/.cursor/skills/…                      ④ 拷贝
        │
其他工程的 Agent：读 SKILL.md → 静态分析 / query 出候选 → 上机挑选   ⑤
```

## 1. 放先验：`knowledge/`

`python3 tools/new_arch.py <arch>` 会创建外层独立项目，复制 `selfstudy/` 代码与工具，
并创建空的 results、priors 和 claims 模板。`--from` 可选择已经采用平铺包结构的来源架构。
已有目标项目不会覆盖，不支持 `--force`。脚手架不复制原始资料、测量、生成物或来源架构的测试，
也不执行项目；发布前需补齐目标测试与测试配置，具体文件名见新项目 README。
模型规则必须在新架构重新验证。先验全部可选，格式见 [knowledge/README.md](../knowledge/README.md)：

| 先验 | 作用 |
|---|---|
| `target.lds_bytes` 等 | 汇编器探测不到的目标参数（`target.py`） |
| `reference_wmma` | 通用实验族使用的 WMMA 类（默认自动选） |
| `classes` | 新指令：加入指令目录，所有实验族都会测它 |
| `window_x` | 额外放进 WMMA 窗口实验的指令 |
| `facts` | 待核对的结论（间隔、VALU 槽、能否共发、切换间隔、依赖距离、非法 opcode）；自学后逐条判定 confirmed / contradicted / unverified，报告写进 skill |
| `notes` | 原样写进 skill 的说明 |

公共手册与已有 skill 放进 `../knowledge/{manual,skills}/`，专属资料放进 `knowledge/`；
在 `knowledge/SOURCES.md` 登记研究采用的资料、可信度和分发规则，公共 SOURCES 登记公共资源本身。
生成 skill 时只复制 distribute = yes 的条目到 `assets/knowledge/`。
**实测永远优先**：先验不会改变测量结果，只用于增加探针和核对。

### 1.1 理论阶段：`theory/`

不需要 GPU。Agent 读资料（PDF 先用 `theory extract` 转成带页标记的文本），按主题写文档，并把每条结论写进 `claims.json`。

- 能自动核对的结论带 `fact` 或 `asm`；
- 理论决定不了或不确定的写成 claim 测试 `test`（计时或结果比对），自学阶段 `claimtest` 步骤上机判定。

pipeline 的 `theory` 步骤检查格式并跑汇编器核对；`verify` 步骤在 patterns 之后把每条结论与实测对账。
结果进入 skill 的 SKILL.md 第 4 节、`references/verification.md` 和 `references/experience.md`（claim 测试的用例与数据）。设计与规则见 [12](12-agent-runbook.md)。

## 2. 完整运行自学：`pipeline`

| 步骤 | GPU | 做什么 | 产出（`selfstudy/results/`） |
|---|---|---|---|
| target | | llvm-mc 探测 SCHED_MODE、s_wait_alu、MSB、TDM、barrier 形式、最大 VGPR | `target.json` |
| isa | | 从 LLVM 读出全部 `v_wmma*` / `v_swmmac*`，逐个试汇编得到操作数形式 | `wmma_forms.json` |
| avail | | 每个指令类试汇编，不可用的类及用到它的用例自动剔除 | `avail.json` |
| theory | | 检查 `theory/claims.json` 的格式，跑汇编器类结论（没有理论阶段时跳过） | |
| hwcheck | ✓ | 每个 WMMA 类单独执行一次，剔除硬件不执行的 opcode | `wmma_hw.json` |
| study | ✓ | 全部计时实验族（单条、流、配对、窗口、切换、延迟、SGPR、依赖、barrier…） | `raw/*.json.gz` |
| hazard | ✓ | 正确性探针：每类 WMMA 每种依赖的最小安全距离（3 种数据 × 2 种模式） | `wmma_hazard.json` |
| claimtest | ✓ | 理论阶段写的 claim 测试（计时 / 结果比对）上机并自动判定 | `claim_tests.json`、`raw/claims.json.gz` |
| fit | | 学习模型参数 | `knowledge.json` |
| evaluate | | 模型 vs 实测（只报告） | |
| patterns | | WMMA 图样 + 先验核对（含 claims 中的 fact） | `wmma_patterns.{md,json}` |
| verify | | 每条理论结论与实测对账 | `verification.json` |
| rules | | 每类非 WMMA 指令的规则 | `other_instructions.{md,json}` |
| probes | | 全部探针 kernel 源码归档 | `probes/` |
| skill | | 生成 skill | `skills_out/skills/wmma-interleave-<arch>/` |

- 可续跑：完成的步骤记在 `results/pipeline.json`；中断后直接重跑，`--from STEP` / `--only STEP` 指定范围，
  `--force` 重做。study / hazard / claimtest / hwcheck 在步骤内部也只跑缺的用例。
  gfx1250 自带的结果已把全部步骤记为完成：只重新生成文档用 `--from patterns`，补测新加的用例用 `--from study`。
- 已有测量只追加：在自带结果上重测已有用例（`--force`、`claimtest run ID`、`study --cases` 不带 `--no-save`）会被拦下，
  要么指向副本（`SELFSTUDY_RESULTS`），要么在用例定义确实改了时设 `SELFSTUDY_OVERWRITE=1`。
- 输出位置：`SELFSTUDY_RESULTS` 管 results；`--skill-out` / `--probes-out`（或 `SELFSTUDY_SKILL_OUT` / `SELFSTUDY_PROBES`）
  管 skill 与探针归档。三个都指到 /tmp 就可以试跑而不动工程文件。skill 目录会被整个删除重写，不是 skill 的非空目录会被拒绝。
- `--dry`：不用 GPU，执行 target / isa / avail / theory，并把全部探针 kernel 与 claim 测试（测过的也算）汇编一遍，
  用来在拿到硬件前确认工具适配了新架构。会重写 target / wmma_forms / avail.json（工具链没变时内容不变），不做测量。
- 窗口实验（wmmawin）只测每个窗口组的代表类，组由 wmma / alulat 实测自动划分，所以要按 study 的族顺序运行。
- 时间（gfx1250 参考）：上机每 24 个用例一个 kernel，约 1 秒多（wmmawin 7007 个用例约 7 分钟）；全部计时用例约 1.4 万个；生成部分约 1 分钟。

## 3. 产出的 skill

```
wmma-interleave-<arch>/
├── SKILL.md                         静态分析流程（数值已填入）、正确性规则（理论 + 实测）、query 用法与示例输出、上机挑选建议、精度表、先验摘要
├── references/
│   ├── wmma-patterns.md / .json     全部 WMMA 类：类型表、每组窗口图样与全部 X 的容量、切换表、依赖安全距离、非法 opcode、先验核对
│   ├── other-instructions.md / .json 全部非 WMMA 类：13 组窗口容量矩阵、单元 / 延迟 / 队列 / 在途上限、全部模型参数、SGPR 联锁表
│   ├── verification.md              每条理论结论的来源页码与对账状态
│   ├── experience.md                claim 测试：用例、判定条件、原始数据与结论
│   └── theory/                      理论文档、claims.json、evidence/
├── assets/knowledge/                SOURCES.md、priors.json 与 distribute = yes 的资料（gfx1250 的手册、槽位图都不分发）
└── scripts/selfstudy/        模型与工具，query / sim / optimize 可直接运行；results/ 只带运行所需的
                                     knowledge.json、sizes.json、wmma_forms.json、avail.json、wmma_hw.json、target.json
```

skill 是精简版（gfx1250 约 2 MB）：`scripts/` 不带原始测量（`raw/`、`wmma_hazard.json`）和 results 里已在
`references/` 的文档副本。需要这些数据的 fit / evaluate / patterns 等重新学习步骤只在自学工程里运行。
保留哪些文件由 `skill.py` 的 `RUNTIME_RESULTS` 决定；给运行时工具加了新的结果文件时，要同时加进这个列表（`test_skill_scripts_carry_runtime_results_only` 会检查）。

**完整性**：覆盖目标上全部可执行的 WMMA 类（gfx1250：129 类、13 个窗口组）。
**详细性**：每一类其他指令（gfx1250：81 类，含 barrier 组合）在每个窗口组里都有实测容量与超出代价，
外加发射单元、延迟、队列、在途上限、SGPR 联锁等规则。

## 4. 拷贝

整个目录复制即可（gfx1250 约 11 MB），不依赖本工程路径。运行脚本只需 Python 3（标准库）：
`export PYTHONPATH=<skill>/scripts`。

## 5. 其他工程的使用方式

1. Agent 读 `SKILL.md` 第 3 节，按表手算：归类 → 下界 → 硬约束 → 窗口预算 → 放置 → 估算 → 3–5 组候选。
2. 能运行 Python 时，用 `query --wmma A*8,B*4 <其他指令…> --top 5 --json cand.json` 得到逐拍时间线和汇编。
   例：`--wmma f16*8,fp8*4 salu*3 valu*50 ds_load*4 tdm s_waitcnt*3 barrier` 在 gfx1250 上朴素排布 145 拍、
   最优约 103–106 拍（下界 80）。
3. 把候选放进真实 kernel 上机，在最好的一组附近做小范围移动，得到实际最优。

## 6. 验证情况与限制

- gfx1250：全流程实测；模型总体逐条一致 93.3%，窗口族 93.4%；priors.json 的 9 条先验全部 confirmed；
  理论结论 137 条：derived 46、confirmed 80、contradicted 9（均写明原因）、unverified 2；其中 17 条由 claim 测试判定（见 12）。
- gfx1201（原合并工程的历史记录，LLVM 已支持，无对应硬件）：当时的 `new_arch` + `pipeline --dry` 通过，890 个探针 kernel 全部能汇编
  （无 MSB / TDM 时自动省略相应 prologue 与指令类）。
- 不能离线验证的部分：新架构上 GPU 的执行、ATT 解码器是否支持该架构、新硬件特有的规则
  （模型中没有的机制会表现为 evaluate 精度下降，需要新增实验族与规则，见 [08-porting-guide.md](08-porting-guide.md)）。
- LLVM 中目标还是占位（例如尚无 WMMA 定义）时，avail 步骤报错 “no WMMA class assembles” 并停止；需要更新 ROCm LLVM。
