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
