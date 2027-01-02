# 第六阶段 · 模型和工具运行时

使用 Linux、Python 3.12、Git 和支持用户命名空间的 bubblewrap。从可信工具检出目录启动。模型接口与实测覆盖见[供应商](providers.md)。生产生成器无需安装本服务。只把明确获准共享的任务、源码和测试输出发给已授权的端点。

## 一次性演示

演示会在新目录里创建合成 Git 仓库、可信角色表和任务。已有 AMD 环境时直接运行以下命令。每个 serve --once 只调度一个步骤，断线返回 retry 时再次运行该命令。演示会使用真实模型额度。

```bash
umask 077
demo=$(mktemp -d)
python3 -B examples/agent_demo.py "$demo"
export HARNESS_HOME="$demo/home"
run_demo_harness() { python3 -B -m harness --root "$demo/fixture" "$@"; }
run_demo_harness submit "$demo/job.json"
run_demo_harness serve "$demo/roles.json" --once
run_demo_harness serve "$demo/roles.json" --once
run_demo_harness job span-demo
```

检查任务状态、两个角色的 answer.json、checkpoint.json 和 output/actions。确认最后一次通过的评审对应所需补丁。复制 job 中 review 步骤的 approval_digest 值到 APPROVED_DIGEST，执行以下命令。不要将摘要自动传给应用命令。

```bash
run_demo_harness apply span-demo "$demo/roles.json" --approve "$APPROVED_DIGEST"
git -C "$demo/fixture" diff
python3 -B "$demo/fixture/test_ranges.py"
```

应用需要明确提供摘要，原仓库必须干净且 HEAD 不变，工具版本、配置和已封存证据都须一致。应用前在新快照中重跑两套测试，仅修改已跟踪且明确授权的现有文本文件，不自动暂存或提交。交付仍须走原有 check 和独立泛化审查。不同上下文的同模型评审不能证明供应商独立。

## 配置和权限

生成的 roles.json 可作为配置模板。workspace 是授权候选仓库的绝对路径。providers 映射服务别名到协议、模型、端点和限额。roles 映射角色名到 provider、mode、files、writable、tests 和 experiments。可用同一服务配置不同模型。配置由管理员放在候选外，任务只能引用预设角色。请将服务目录和配置设为验收账户独占。

- edit 可以读取、搜索、修改白名单文件并查看 diff。review 依赖唯一 edit 步骤，恢复同一补丁但不提供写工具。inspect 至少要有实际读取或搜索结果。配置的测试须全部通过。
- tests 和 experiments 均为名称到固定 argv 数组的映射。只能在隔离 CPU 副本中运行。模型无法提供任意 shell 或参数。实验结果不替代测试。GPU 仍用管理员授权的 gate 步骤。配置时应排除所有秘密、历史答案、私有盲测以及可改变验收标准的间接依赖。静态路径检查无法推断任意程序的动态导入。
- 默认最多 12 轮，每轮至多 8 次调用，单条工具回复最多 6000 字符。turns、context_chars、token_budget 可按角色设置。按完整交互组淘汰旧上下文，系统指令和任务始终保留。每轮封存恢复点。断线重调度仅复用匹配的上下文和补丁，重新测试。限流按供应商配置有界重试。缺失用量、超限、非法工具或截断响应不能通过。令牌记账依赖供应商回报，已发出但未收到回执的费用无法精确核对。需要硬费用上限时同时在供应商侧设限。
- 保留 examples/roles.json 中的传统 stdin/stdout 工作进程。禁用旧 gateway=true 任意宿主命令。工作进程无外网，临时输出不挂回宿主，标准输出仅接受受限 JSON，标准错误仅记录长度。模型服务统一由可信代理发起。不要把不受信任的 Git 本地配置、过滤器或钩子部署在宿主。管理员需保护账户、系统库和解释器，不能把同 UID 的宿主 shell 当作安全边界。

## 常驻服务和凭证

交互式使用已导出的 AMD_LLM_API_KEY、AMD_LLM_USER，无需把它们复制到配置中。不要用 set -x、打印环境或把值写进命令行。常驻服务可用 systemd 用户单元。将下列路径替换为真实绝对路径。凭证文件独立于仓库，权限 0600，每行形如变量名等号值，只包含所需的两个 AMD 变量。不要在单元中直接写值。

```ini
[Unit]
Description=Harness role worker
[Service]
WorkingDirectory=/absolute/trusted-tools
Environment=HARNESS_HOME=/absolute/private/state
EnvironmentFile=/absolute/private/amd.env
UMask=0077
ExecStart=/usr/bin/python3 -B -m harness serve /absolute/private/roles.json
Restart=on-failure
[Install]
WantedBy=default.target
```

保存为 ~/.config/systemd/user/harness-agent.service 后运行 `systemctl --user daemon-reload` 和 `systemctl --user enable --now harness-agent.service`。用 `systemctl --user stop harness-agent.service` 停止。SSH 客户端在主机上使用同一可信工具版本和 HARNESS_HOME 查询或提交任务。无需把凭证传给远程客户端。
