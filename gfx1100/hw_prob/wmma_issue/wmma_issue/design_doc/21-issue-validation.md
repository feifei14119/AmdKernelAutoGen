# 21　逐指令发射模型复测与未通过项

2026-12-17，gfx1100，RX 7900 XTX。此页所有发射误差均为解码 ATT tick，逐行精确要求相对发射时刻完全相等。稳态周期与排序另见[四 wave 资源模型](20-resource.md)。

## 变更

- issue_queue 扩展独立整数、向量和标量操作，区分普通与慢速向量指令、空等待和正常发射。寄存器冲突回退。IU4 用独立的回边相位；在旧 wmma_steady 的 IU4 交替子集上扫描容量 7–10 和回边 15–42，选出的有效容量为 8，回边基数 34，另一半精确行数由 1098 增至 1568。慢指令单独限制发射距离并把有效队列上限减到 7。这些是观察到的模式，不能解释为芯片内部队列规格。
- model.loop_timeline 接收静态指令和循环次数，在模拟历史与 sim --loop 入口使用相同的递推。memory_issue 对以矩阵开始、有显式循环分支、同一种矩阵操作的特定循环估算内存发射间隔。将 WMMA 后进入内存路径、连续内存发射、返回计算路径及循环尾残余压力分开。归一化 ds_write 别名，按写入字数估算返回间隔，依赖计数等待单独处理。仅为 ATT 估计。阈值来自历史探针，尚不能保证一般的多重依赖或嵌套分支正确。原 simulate 单次块与 query 搜索没有该循环观测条件。
- 预测使用指令、寄存器和可用的静态地址。没有用测试名或目标测得时间查表。issue_audit 仅在打分阶段配对旧测量。新采集在副本中执行，保留原始结果。模型迭代期间已看过全量复测的误差，该组数据属于复现测试。
- acceptance --run-tests 收集整个 tests 目录。汇编生成测试在临时目录重新探测本机能力，不刷新历史 target.json。验收仍检查环境、真实测量、正确性、hazard、模型状态和 90% 逐行门槛。

## 三个独立分母

|数据|结果|含义|
|---|---|---|
|原存档，6126 个用例|41.72% → 73.9%，平均绝对误差 51.95 → 7.16 tick|同一数据修复前后对照|
|当前环境，268 批全量重新采集|129752/175435 行精确，73.96%，3592/6126 整例精确|未通过 90% 门槛|
|冻结公式后新增 120 个组合|6761/7128 行精确，94.85%，111/120 整例精确|限定指令组合的独立检验，未并入上面两组|

全量重测中同一个循环内有 31459 行的最小与最大发射位置不同。6038 个用例与旧记录的指令、角色和地址序列相同，可对齐的 169065 行中 156850 行的中位数相等，约 92.77%。这说明复测本身存在差异；该比例不构成数学上限，也不能用来扣掉误差。当前环境 wmma_queue_v3 为 94.20%，wmma_convergence_v2 为 91.54%，wmmawin 为 64.55%，dep 为 28.46%，transdep 仅 10.49%。主要问题仍为慢向量与数据相关、访存前后的互锁、竞争和循环入口相位。

独立组合使用 12 种 WMMA 和新的 12 组重复序列。等长 3/5/7/9 个 v_add_f32 的 48 例精确 4088/4176 行，不等长的 48 例精确 2097/2376 行。另有 24 例同一种 DS 或 global 读写与 WMMA 交替，精确 576/576 行。9 个不完全匹配例中，相位偏移能令后续多行同时差几个 tick。不能把这 24 例外推到真实多 wave GEMM。

## 复现

在内层目录执行。issue_repeat_v1.json.xz 存档保留各次测量、逐轮位置、哈希及静态序列。issue_unseen_v1.json.xz 为独立样本。旧 evaluate 和新 acceptance 都应保留真实退出码；本版未通过，不得发布为通用已验证模型。

~~~bash
python3 -B -m selfstudy.issue_audit | cmp - selfstudy/results/issue_repeat_v1.json
python3 -B -m selfstudy.issue_holdout | cmp - selfstudy/results/issue_unseen_v1.json
python3 -B -m selfstudy.evaluate --check --worst 0
~~~

完整真机复测使用隔离目录，按顺序运行。复测需要当前 ROCm 工具链及 ATT 解码器。

~~~bash
r=$(mktemp -d)
cp -r selfstudy/results "$r/results"
export SELFSTUDY_RESULTS="$r/results" SELFSTUDY_WORK="$r/work"
python3 -B -m selfstudy.target --force
python3 -B -m selfstudy.study --force
python3 -B -m selfstudy.issue_audit --collect "$r/results" --archive "$r/new.xz" >"$r/new.json"
python3 -B -m selfstudy.issue_holdout --gpu --archive "$r/unseen.xz" >"$r/unseen.json"
python3 -B -m selfstudy.acceptance --run-tests
~~~
