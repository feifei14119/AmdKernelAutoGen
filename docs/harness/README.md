# 本地开发 Harness

在可信工具检出目录使用 Python 3.12。候选路径和外部证据目录分别传入。正式生成器无需导入 Harness。参见[起点](baseline.md)。任务 JSON 使用 examples/workflow.json 的格式，base 在创建时解析为不可变提交。候选必须先提交到开发分支，check 是交付提交前的检查，不执行 git 写操作。未指定的权限一律不授予。不要在待修改的候选中加载验收工具。

```bash
export HARNESS_HOME=$(mktemp -d)
python3 -m harness create examples/workflow.json
python3 -m harness status workflow-demo
python3 -m harness run workflow-demo workflow
python3 -m harness check workflow-demo
python3 -m harness history workflow-demo
# 将返回的实验 ID 传给 verify 或 reproduce
```

对上述每个命令可在子命令前加 `--root /absolute/candidate`。未跟踪或未提交内容阻止验收。不同提交、不同任务约束或不同工具版本的结果不能复用。运行超时和不可用的环境保留为未决。历史实验按执行顺序索引，重放产生新 ID，不执行记录中可能过期的任意 shell 命令。证据 home 必须由验收方独占并保护。SHA-256 用于发现损坏，不能防止有权同时重写索引和文件的人篡改。

CPU 门包括 workflow、public、mlop_cpu、simulator 和 model_cpu。各自复用无历史资料检查、公共隔离、固定题测试、模拟预估留出和真实权重 CPU 路径。模型依赖本地权重。GPU 门为 peek 和 mlop。启动正式全量前确认磁盘容量和超时预算。失败不能通过重跑择优覆盖，修复后应使用新提交。check 未满足门时非零退出，status 可用于只读查询。

## 隔离与调度

第一阶段提交为 `96f4179`。第二阶段使用 Linux、Git、bubblewrap、用户命名空间和本机已初始化的子模块。开发副本共享 Git 元数据，验收快照独立检出。以下命令沿用上面的 HARNESS_HOME，每个名称仅首次创建时可用。

```bash
python3 -B -m harness worktree experiment HEAD
python3 -B -m harness freeze baseline HEAD
python3 -B -m harness inspect baseline
python3 -B -m harness queue
```

worktree 返回 detached HEAD 开发目录。freeze 只取指定提交，inspect 重新核对源文件、索引、子模块与清单。运行门时另建快照。GPU 门和 GPU 重放均需显式传入 `--gpu`。仅使用 AUTO，监测发现冲突时应排查其他用户或服务，不要修改频率设置。短时干扰可能落在两次采样之间。

同一用户、同一主机 /tmp 中的队列协调所有证据目录。queue 仅显示等待票据。CPU 和编译可并行，独占请求排队后阻止新的共享任务插队。进程退出释放内核锁。外部程序不会自动加入队列。隔离面向受管理的本地开发，无法抵御拥有宿主账户权限的攻击者或 GPU 驱动漏洞。保存原始失败副本，清理前先归档对应实验及其输出。

## 独立泛化审查

第二阶段为 `ef1b2dc`。候选与任务基线不同会自动追加 metamorphic 门并要求独立审查。由可信验收账户创建任务、保存私有输入和调用评审服务。不要向开发者开放该账户、原始实验目录或同权限 shell。使用独立的、没有开发上下文的 AI 进程。可信管理员负责核实身份和命令来源，身份字符串本身无法证明独立性。

```bash
python3 -B -m harness --root /absolute/candidate review task-id /private/config.json
```

配置为 JSON 对象。authors 为开发者 ID 数组，reviewer 为不同的评审 ID，command 为可信评审服务的 argv，evidence 提供常数来源、反例、原始性能和失败摘要。评审程序从 stdin 接收单份 JSON，按 instruction 返回 decision、reviewer 和每个问题对应的理由。suites.holdout 和 suites.blind 分别为非空数组，每项提供 argv、input 和 expected 字符串（argv 为字符串数组）。在隔离的源码根目录运行 argv，stdin 传入 input，stdout 逐字节比较 expected。每个输入执行前即登记，同一验收库内相同非空输入（即使命令不同）不能再次用于盲测或留出。回归时使用普通开发测试。语义相同的变体须由验收者排除。开发者仅接收汇总。实验 ID 改变需重新审查。

## 本地服务与远程访问

第三阶段为 `5e9ee1e`。在可信工具目录运行以下示例。用相同的绝对 HARNESS_HOME。SQLite 队列仅在主机本地访问。远程终端通过 SSH 登录该主机，在相同目录执行 submit、job、cancel。不要在网络文件系统上共享数据库。

```bash
export HARNESS_HOME=$(mktemp -d)
python3 -B -m harness submit examples/job.json
systemd-run --user --unit=harness-worker --property=Restart=on-failure \
  --working-directory="$PWD" --setenv=HARNESS_HOME="$HARNESS_HOME" \
  /usr/bin/python3 -B -m harness serve "$PWD/examples/roles.json"
python3 -B -m harness job inventory-demo
# 取消未完成任务
python3 -B -m harness cancel inventory-demo
```

无 systemd 时用前台 serve 或进程监管器，追加 --once 可只处理一步。跨注销运行需要主机启用长期用户服务。示例用两个本地角色检查真实 Git 清单和对象连通性。角色表由管理员部署，任务只能指定角色。普通角色在无网络只读副本内从 stdin 接收 role、objective、prompt、revision 和直接依赖的答案，stdout 返回包含 status、summary、tokens 的 JSON，可附 patch。服务不自动应用补丁。第六阶段起禁用 gateway=true 宿主命令，网络访问统一经[模型代理](runtime.md)。请勿将未经授权的私有数据交给外部服务。验收步骤使用 role 为 gate，task 和 gate 指定已创建的验收任务和门。GPU 还需步骤 gpu 为 true 且服务传入 --gpu。任务执行成功不代替 check 的交付验收。

预算字段 seconds、gpu_seconds、max_attempts、max_experiments、max_failures、max_tokens 分别控制总运行时间、GPU 步骤时间、每步尝试次数、总尝试次数、累计失败和令牌用量。服务端需同时限制单次模型调用，任务服务只能在收到用量后核算令牌预算。任务工作进程异常退出后由下一次 tick 核查 PID、启动时间、快照和证据，再决定是否重派。

### 逐题恢复

MLOP 日常性能回归与交叉验证默认只跑[七题子集](../../gfx1100/mlop/gemm/regression/README.md)。MLOP 运行在独立快照，使用受信起点中的预算声明。运行中可检查 HARNESS_HOME/checkpoints 下各运行 ID 的逐题清单。手动恢复使用 `python3 -B -m harness run TASK mlop --gpu --resume-id RUN_ID`。服务自动查找同一任务和源码最近的中断记录。保留整个证据库和先前快照，原始候选清单中的绝对路径仍指向原实验。已开始计时但没有封存的题需独立审查，禁止静默换用下一轮。

交叉验证先用 `python3 -B -m harness.adapters.mlop_cross --archive ARCHIVE` 核对历史参考，再加 `--outputs OUTPUT --snapshot SNAPSHOT --out CROSS --gpu`，将标准输出重定向到独立 JSONL 文件。保留原始 S6 构建。省略 --gpu 可读取已完成的交叉面板。不要把仅离线核对参考的结果计为真机复现。

## 研究与失败回放

第四阶段为 `e43f63b`。研究入口和失败记录复用已冻结的 Git 提交及受信检查器。以下命令在可信工具目录执行。

```bash
python3 -B -m harness create examples/research.json
python3 -B -m harness run research-demo research
python3 -B -m harness check research-demo
python3 -B -m harness failures gfx1100
python3 -B -m harness.dataset --home "$HARNESS_HOME"
```

每次门执行失败或证据不足时，regressions 目录会生成指向原始实验的 JSON 用例。用 `python3 -B -m harness regress TASK` 在新候选任务上批量回放同项目且在当前范围内的失败门。相同门合并执行，GPU 需显式传入 --gpu。回放重走受信入口，不执行失败日志中的命令。用例只保证重放整个相关门，具体反例还需结合结构变形报告。未决和失败都会留档。生成的研究结果不能直接修改生产排序逻辑、验收阈值或盲测输入。硬件历史观测、模拟器实验和新的硬件验证应分别解读。
