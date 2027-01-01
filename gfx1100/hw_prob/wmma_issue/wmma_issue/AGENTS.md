> **已停用 · 2026-12-17**　保留目录及历史材料。禁止按旧说明运行、导入或维护本项目。新增实测统一使用 [gpu_sim_prob](../../gpu_sim_prob/README.md)。

以下为历史记录，原执行指令已失效。

# Agent 手册：gfx1100 WMMA 穿插自学

新硬件或工具链先做[迁移校验](design_doc/19-port-clock-check.md)，重新检查追踪扰动和候选排名。
涉及 WMMA 耗时、利用率或候选排名时，先读[时钟校准与验收](design_doc/18-clock-domains.md)。区分 ATT tick、同 wave 的 SHADER_CYCLES 差值和 REALTIME。禁止用统一倍数换算或按 ATT 单独淘汰性能候选。固定窗口之外报告未验证。通用逐指令模型须单独通过 evaluate --check，不能用稳态回放或单元测试代替。

本项目位于 `gfx_hw_prob/gfx1100/wmma_issue/`，仅包含 gfx1100。
本次拆分迁移后由用户先审查；在用户要求执行前，不运行测试、构建、流水线或 GPU 采集。
通用方法中的其他架构案例保留作参考，当前目标的结论以本项目资料和测量为准。

架构只在外层 `gfx_hw_prob/<gfx>/` 区分。`selfstudy/`、`theory/`、`probes/`、
`skills_out/docs/` 直接存放内容，不再创建 `gfx1100/` 或其他架构子目录。
Python 入口为 `python3 -m selfstudy.<模块>`，默认目标由 `selfstudy/paths.py` 明确指定。

公共资料在 `../knowledge/`，prob 专属资料直接放在本项目 `knowledge/`。
`priors.json`、研究用 `SOURCES.md` 和本研究的阅读记录固定放在专属目录。
来源文件先查专属目录，再查公共目录；公共 SOURCES 只登记公共资源，两张登记表不自动合并。
现有 claims 使用 303 页的 `manual/GFX11_Shader_Programming.pdf`，须保持其文件名与页码。

本工程由 AI Agent 自主执行：读先验 → 理论推导 → 真机自学 → 验证理论决定不了的问题 → 打包 skill。
本文件是执行手册；设计说明见 [design_doc/12-agent-runbook.md](design_doc/12-agent-runbook.md)。

四 wave 性能查询使用[受验证范围限制的 service](design_doc/20-resource.md)。保留实测、预测和拒绝结果的区别。通用发射模型的[独立检验与完整验收](design_doc/21-issue-validation.md) 分开报告。未过完整门槛时保留 experimental 状态，禁止把局部结果当作全量精度。

## 0. 环境与硬约束

```bash
cd <本目录>; export PYTHONPATH=$PWD
export ROCM_SDK_CORE=<ROCm 根目录>     # 上机需要；没设时依次用 $ROCM_PATH、/opt/rocm。不要设置 HIPCC，runner 会自动编译
export SELFSTUDY_WORK=/tmp/ssw          # kernel / trace 工作目录
```

试跑或演示时不要写进工程自带的结果，把三个输出都指到别处：

```bash
cp -r selfstudy/results /tmp/res && export SELFSTUDY_RESULTS=/tmp/res
python3 -m selfstudy.pipeline --from patterns --skill-out /tmp/skill --probes-out /tmp/probes
```

用完 `unset SELFSTUDY_RESULTS`。只想看一个用例的结果、不想落盘时，用 `study --cases 名字 --no-save`。

工具链只需要 ROCm 自带的 LLVM（clang、ld.lld、llvm-mc、llvm-objdump）、hipcc 和 rocprofv3。若 `../knowledge/skills/` 的参考 skill 带有依赖其他工具链的检查器，它们只作资料阅读，自学流程不运行，也不要为此安装额外工具。

- **一次只跑一个 GPU 任务**（study / hazard / claimtest / hwcheck / query --verify / replay），等它结束再开下一个。
- **已有测量不可改写**：`results/raw/`、`wmma_hazard.json`、`wmma_hw.json`、`claim_tests.json` 的 raw 只能追加新用例，不能编辑或删除旧值。
  工具会拦住：在工程自带的 results 上用 `--force`、`study --cases`（不带 `--no-save`）、`claimtest run ID` 重测已有用例时直接退出并给出提示。
  重测放到副本里（`SELFSTUDY_RESULTS=/tmp/...`）；只有用例定义确实改了、旧数据作废时，才设 `SELFSTUDY_OVERWRITE=1` 覆盖，并在 claim 的 evidence 里说明原因。
- `knowledge/` 和 `../knowledge/` 是先验，只能新增和登记，不能改写原始资料。
- 标注 `distribute: no` 的资料（如编程手册）不能整段复制到 `theory/` 文档或 skill 里，只写结论和页码。
- 临时文件放 `/tmp`；不要修改用户工程里的 kernel 文件。
- 结论冲突时**以实测为准**，但不删掉原结论：在 claims 里保留原结论，让状态显示为 contradicted。

## 1. 阶段与完成标准

| 阶段 | 做什么 | 产出 | 完成标准 |
|---|---|---|---|
| 1 准备 | `tools/new_arch.py <arch>` 在 `gfx_hw_prob/<arch>/wmma_issue/` 创建独立骨架（当前架构已就绪；已有目标不会覆盖）；补齐目标测试 | `selfstudy/`、`knowledge/{priors.json,SOURCES.md}`、`theory/claims.json` | `pipeline --list` 能运行 |
| 2 收资料 | 共用手册与 skill 放进 `../knowledge/{manual,skills}/`，专属资料放进 `knowledge/`；在专属 SOURCES 登记研究采用的资料与分发规则，公共 SOURCES 登记公共资源来源 | 同左 | 每个文件都已登记 |
| 3 理论 | `python3 -m selfstudy.theory extract`，读 `theory/sources/*.txt`、专属图表与公共 `../knowledge/skills/` 的参考资料，按 §2 写文档和 claims；推不出 / 不确定的写成 claim 测试（§3） | `theory/*.md`、`claims.json` | `theory check` 退出码 0，且没有“only a probe plan”提示；assembler 类 claim 全部 confirmed |
| 4 汇编检查 | `python3 -m selfstudy.pipeline --dry`（汇编全部探针与 claim 测试，测过的也汇编；不上机） | `results/{target,wmma_forms,avail}.json` | 退出码 0 |
| 5 自学 | `python3 -m selfstudy.pipeline`（可续跑，完成的步骤记在 `results/pipeline.json`；工程自带的结果已全部记为完成，补测新用例用 `--from study`；`claimtest` 步骤上机判定 claim 测试） | `results/` 全部（含 `claim_tests.json`）、`probes/` | 各步骤完成；`evaluate` ALL rows ≥ 90% |
| 6 验证 | 审查 `claimtest list` 与 verify 报告里的 contradicted / unverified（§3） | 修正的 / 新的 claim 测试；claims 的 `evidence` | 每条 contradicted 都核对过测试本身（对照组、敏感性）并写明原因；每条 unverified 要么有测试，要么在 evidence.note 写明为什么测不了 |
| 7 打包 | `python3 -m selfstudy.pipeline --from patterns`（`--skill-out` 改输出目录；目标目录会被整个删除重写。生成的 skill 是精简版：`scripts/` 只带运行模型所需的参数文件，原始测量留在工程里，见 design_doc/11 §3） | `skills_out/skills/wmma-interleave-<arch>/`（含 `references/experience.md`） | 测试全过（`python3 -B -m pytest -q -p no:cacheprovider tests/`）；`references/verification.md` 中每条 contradicted 都带测试数据或 evidence 说明 |
| 8 报告 | 给用户：新发现、手册与实测的冲突、仍未确认的问题、精度 | 回复 | - |

## 2. 写理论结论

一个主题一份文档（槽位、hazard、操作数、scale、MSB、等待 / 计数器、正确性方法；新架构有新机制就加主题）。
gfx1250 的 [theory/](../../gfx1250/wmma_issue/theory/README.md) 是完整示范。

每条结论在 `claims.json` 里有一条记录（格式：`python3 -m selfstudy.theory -h`）：

```json
{"id": "scale.src_ignores_msb", "topic": "scale", "doc": "scale-operands.md",
 "statement": "一句话结论",
 "sources": [{"path": "manual/X.pdf", "page": 44, "section": "3.3.2.3"}],
 "verify": "none | assembler | hw",
 "fact": {...}, "asm": {"accept": [...], "reject": [...]}, "test": {...}, "evidence": {...}}
```

`verify` 的选法：

- `none`：手册写得明确、没有疑点的定义或方法。
- `assembler`：汇编器能判定的（操作数约束、编码）。写 `asm.accept` / `asm.reject`。
- `hw`：其余情况。
  - 能被自学测量覆盖的，写成 `fact`，`verify` 时自动比对。fact 的种类见 `selfstudy/priors.py` 文件头：间隔、VALU 槽位、能否共执行、切换间隔、hazard（`max` 表示手册给的上限）、模型参数（`param`）、非法 opcode。
  - 覆盖不了的写 claim 测试 `test`（§3）。实在写不出测试时才只写 `probe`（文字测法），并在报告里说明。

**必须标成 hw 的情况**：

- 手册带内部批注，例如 "has this been verified?"；
- 两处手册自相矛盾（两种说法各写一条 claim）；
- 结论只来自图片或经验；
- 从手册推出的、手册没有直接写的结论。

不要为了好看去改 claim 的写法，让它和实测一致。claim 记录的是资料怎么说的。

**早期手工结论不是资料**。自学项目之前手工整理的 skill、历史标定（例如 gfx1250 的两轮上机 r1 / r2）不放进 `knowledge/`，也不能当 claim 的来源。按知识点逐条拆开：

- 能从手册、图表、已有 skill 推出的，改引这些资料写进 theory（例：DS 与 set 之间放有用 SALU/VALU 可避开空洞，由手册 §5.3.3 共发射表推出）；
- 只有实测依据的，交给自学阶段：先查现有实验族是否已经测到并拟合；没测到的，在 `experiments.py` 加实验族，或从资料找出依据写成 claim 测试；
- 方法类（还原指令流、约束图、复核、读 ATT）改引其依据的手册章节和已有 skill。

gfx1250 的逐条归宿见 [design_doc/12](design_doc/12-agent-runbook.md) §5。

## 3. 验证理论决定不了的问题：claim 测试

资料推不出、说法存疑、互相矛盾的结论，由 Agent 在理论阶段写成 **claim 测试**（claims.json 的 `test`），自学阶段 pipeline 的 `claimtest` 步骤上机运行并自动判定；判定结果就是可信的经验，打包进 skill 的 `references/experience.md`。完整格式：`python3 -m selfstudy.claimtest -h`。

**两种测试**

- `timing`（计时问题：空洞、能否共发射、某个模式位是否生效）：
  - 用例写成类名序列：`stream` 不带 WMMA，`groups` 放在每条 WMMA 之后；也可以写 `"!原始汇编"`。
  - `warmup: 0` 让第 0 组紧跟循环回边；`threads: 64 / 96 / 128` 让其他 SIMD 上的 wave 同时跑该用例（多 wave 争用，计时取 SIMD 0 的 wave，不进拟合）。
  - 断言比较发射拍：`at`、`span`、`gap`、`gaps`；加 `"group": g` 看第 g 组（默认稳态的第 1 组）。
  - 硬件不互锁的依赖（例如 WMMA → VALU 读 D）看不到停顿，计时测不出"就绪"，改用 correctness 测软件间隔。
  - 没有发射拍的指令（`s_set_vgpr_msb`、`s_nop`）量它前后两条指令。
- `correctness`（结果对错：hazard 间隔、操作数取哪个寄存器、某条指令算不算间隔）：
  - block = pre + producer + filler × k + consumer；
  - 结果与 ref（完全有序的正确答案）和 stale（旧值；也可以写显式程序）逐位比对；
  - 断言比较 verdict（ok / flaky / stale / other）或 `min_safe`。

**写测试的规则**

1. 断言写资料的说法，不要先看数据再挑断言。说法含糊时（如“可以规避”），拆成几条可证伪的断言，并在 `note` 里写清含义。
2. 每个测试都要有对照：
   - 计时：同样的序列去掉被测因素；
   - 正确性：ref / stale 不同，即数据敏感（sensitive），否则该用例的判定无效。
3. 测试成立依赖的前提写进 `require`（设置确实生效、对照组表现如预期、另一条 claim 成立）。前提不成立时判为 unverified，不会误判为 contradicted。
4. 用例的正确性寄存器约定（A v8.., B v24.., scale v40.., D1 v64.., v200 清零，filler 写 v232..）见 `claimtest -h`；其他寄存器在 `pre` 里初始化。
5. 先 `claimtest run --dry` 确认能汇编：用例不能汇编会被静默丢弃，判定就会是 unverified。

**运行与审查**

```bash
python3 -m selfstudy.theory check            # 格式；会列出只有文字 probe、还没写测试的 hw claim
python3 -m selfstudy.claimtest run --dry     # 只汇编（全部用例）
python3 -m selfstudy.claimtest run [ID...]   # 上机（不带 ID：只跑没跑过的；带 ID 或 --force：重跑，须在副本里，见 §0）
python3 -m selfstudy.claimtest list          # 每条的状态、每个断言的实测值
python3 -m selfstudy.theory verify           # 汇总进 verification.json
```

判定结果不能直接采信，必须先审查测试本身：

- **contradicted**：
  - 先排除测试缺陷：对照组是否符合预期？ref / stale 是否敏感？filler 前后的包装指令本身是否已经造成等待？设置是否真的生效？
  - 有缺陷：改测试或加 `require`，然后重跑。
  - 没有缺陷：在 `evidence.note` 写明实测结论和适用范围（模式、指令、数据）。
- **unverified**（前提不成立）：
  - 前提不成立本身往往就是新知识，例如“写 EXEC 会等在途的 WMMA”。可以把它写成一条新 claim，并给它写测试。
  - 原 claim 在 `evidence.note` 里写明为什么判不了。
- **confirmed**：无需处理，进入 experience.md。

`evidence.override = true` 让 evidence 的状态压过测试 / fact 的自动结果，只在人工复核后使用。

**其他途径**

- 能用现有测量回答的：用 `analyze` 读 `results/raw/<族>.json.gz`，在 claim 里写 `evidence: {"status", "cases", "note"}`：

  ```bash
  python3 -m selfstudy.analyze                          # 各族用例数
  python3 -m selfstudy.analyze claims 'slots_lds*'      # 稳态 WMMA 间隔与第 1 组各项的发射拍
  python3 -m selfstudy.analyze stream st_v_add_f32 --rows   # 一个用例的逐行时间线
  ```
- 需要大规模扫描的：在 `experiments.py` 加实验族或在 `hazard.py` 加测试。
- 模型需要新规则时：改 `model.py`，再跑 `fit --update` 和 `evaluate`。新规则不能让其他族的精度明显下降（每族 rows 下降不超过 1 个百分点）。
- 最后重跑 `pipeline --from patterns`，确认状态更新。

## 4. 何时停下来问用户

- 没有目标 GPU、ATT 解码器不支持该架构，或者 GPU 任务反复失败（同一错误 2 次）；
- hazard 实测比手册要求还大（手册不够安全），且这一点会改变已经发布的 skill 的结论；
- 需要改写已有测量，或者需要删除 / 替换 `knowledge/` 里的资料；
- 资料的分发许可不明确。
