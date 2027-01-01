# 同类独立后继的 Mode 2 WAR 证伪实验

待否证的命题是同一个完整 wave32 在排空后发射 U，再发射 k 条独立的同类 W，等待 VA_VDST ≤ k 后用 DS 或 global load 覆盖 U 的一个源，U 仍读取旧值。这里 k 为 1 到 8。它与 [U → V 真依赖](Witness.md) 的场景分开验证。只覆盖数据 VGPR，地址、控制流和计数器不参与竞争。

GFX11 Shader Programming Guide §4.7 的 Hardware Notes 提及 TRANS32 与其他操作可乱序报告完成，同类 TRANS32 有序。跨类组合只能当作反例搜索。该探针观察的是结果值，无法直接观测退休先后。即使无等待也可能由于内存返回较慢而观察不到任何错误。**样本不能证明有序退休，不得据此放宽生产端任何等待。**

## 操作和边界

- 每个入口是一条 Mode 2 直线路径，一个 TG，1、2、4 或 8 个完整 wave，前后读回 EXEC 和调度模式。所有初始化分批排空，测量前做 TG 屏障。普通 VALU 取 v_add_nc_u32 两个源，TRANS 取 v_rcp_f32 的唯一源，矩阵取 v_wmma_f32_16x16x16_f16 的 A、B、C。一次只改写一个源，U 的目的地独立。两套物理布局，U、W 的三个类别做完整笛卡尔积。当前每一类仅抽取一条指令，不外推至其他操作码。
- W 之间可以共享只读输入，每条 W 有自己的初值和原地目的地，不读取 U 的任何源或结果，后续 W 也不读取之前 W 的结果。至多 128 VGPR。矩阵 A、B 使用精确半精度整数 1…16、17…32，复制到每个 lane。第 j 条的 C 有 8 个精确 FP32 整数 49+8j…56+8j，j=0 代表 U。普通整数按 32 位模加，倒数使用正的二次幂。核对每个可见字，包括 U 和每条 W 的全部结果。
- 每 lane 的覆盖数据来自 input.bin，使用 witness 的 8 个打包 DWORD，按轮次和 lane mod 16 变化，每个分量不同于旧值。DS 路径先 VMEM 读入并写至每 lane 私有的 32 字节，参与各次访问的内存地址相同且均已初始化。整源覆盖使用一条 b32 或两条 b128，另设单字实验把 A、B、C 中每一个位置独立作为首个 b32 目标。检查整个被选源，包括未改写字。
- 每组对照只有等待不同。D0 和 Dk 的真实指令字只允许 BF880F9F 与 BF880F9F | (k << 12) 的差异，省略等待后要求剩余全部机器字完全相同。k=0 表示没有 W 时独立的 D0、D1、无等待对照，不参加同类判断。复用 witness 的 linked note、描述符、逐指令反汇编、符号边界和主机读回检查框架。每轮打散组序并轮换三种发射顺序，同组三者共享输入、输出地址和初值。每次输出先重置。时间戳为 20 位模差，覆盖了计算、加载和排空，不能拆解为指令延迟或带宽。
- 仅支持普通 DS 和 global load。没有测 LDS_DIRECT、插入其他依赖、带分支/跨轮、部分 EXEC 或其他模式。读回异常需保留原始证据并独立复现。不能接入调度器作为白名单。

## 运行

从 gfx1100 目录运行。每次使用新目录。缺省只准备并编译，生成的主机程序也拒绝启动。指定 --gpu 后模块自行申请 /tmp/gfx1100-sim-UID.lock。先确认没有其他 GPU 任务，依次运行所需面板。需要 ROCm LLVM、hipcc、PyYAML。

```bash
d=$(mktemp -d)
python3 -B -m pytest -q hw_prob/gpu_sim_prob/test_{war_order,witness,release}.py
python3 -B -m hw_prob.gpu_sim_prob.war_order --out "$d/cpu"
python3 -B -m hw_prob.gpu_sim_prob.war_order --gpu --out "$d/smoke" --waves 1 --layouts 0 --ks 0 1
python3 -B -m hw_prob.gpu_sim_prob.war_order --gpu --out "$d/full" --ks 0 1 2 3 4 5 6 7 8
python3 -B -m hw_prob.gpu_sim_prob.war_order --gpu --out "$d/words" --individual --ks 1 2
```

缺省 k 为 0、1、2、4，--samples 必须为 3 的正倍数，缺省 3。每轮每符号有 32 × waves 条 512 字节记录。全 k 组 1800 个符号/波数，默认三轮的原始输出约 1.24 GiB。逐字组 k=1,2 时每种波数 1728 个符号。逐字与整源实验各自使用独立目录。

## 判读

manifest.json 保存 cases、controls、各波数下的 orders、哈希、summary 和 sensitivity。符号编号 id 对应 cases[id // 3] 与 controls[id % 3]。每个波数组的 output.bin 按轮次、orders、lane 顺序，每条记录为 128 个小端 DWORD。索引 0…7 为目标源，8…15 为 U，第 j 个 W 从 8(j+1) 开始。80…85 依次是两次 EXEC、两次 mode、起止时钟。空余应为 0xa5a5a5a5。readbacks.json 保存首处错误、错误 lane 数和每波模差。

- prepared、preparing、incomplete 均无有效测量结论。invalid 表示 D0 或其他观测失败，整次实验不能用于结论。
- summary 的 same、mixed 分别统计同类、跨类 Dk 下仅 U 错误的观测。omitted 和 D1_without_W 仅为对照。sensitivity 按 U 类、空间和 k 汇总同类实验中发生过错误的组数，omitted_bad=0 时连省略等待都没有检测出错误，应特别标记灵敏度不足。独立重复以轮次计，不把 lane 当作独立重复。
- same_pipe_counterexample 是同类 U 结果异常，需要回看同组原始记录、反汇编并重复确认。no_same_pipe_counterexample_observed 只描述已采集条件。controls_only 只测了 k=0。

## 可选原地累加对照

默认面板不变。仅指定 --accumulate 时，U、W 均为矩阵指令，U.C 与 U.D 同址。只覆盖 U.A 或 U.B，所有 W 的累加器各自独立且与 U.D 分离。该组 k 必须大于零，缺省为 1、2、4。再指定 --share-readonly 时，覆盖 U.A 则每条 W 共享 U.B，覆盖 U.B 则共享 U.A。保留未使用的初始化，组间只有 W 的只读源变化。可以同时指定 --individual 逐字覆盖。manifest 的 cases 记录 accumulate 和 share_readonly。原有三种等待对照和判读限制不变。

小面板每种波数、每个命令各 48 个符号。先去掉 --gpu 做 CPU 审计，真机时另用新目录。

```bash
d=$(mktemp -d)
python3 -B -m hw_prob.gpu_sim_prob.war_order --gpu --accumulate --ks 1 2 --waves 1 4 --out "$d/private"
python3 -B -m hw_prob.gpu_sim_prob.war_order --gpu --accumulate --share-readonly --ks 1 2 --waves 1 4 --out "$d/shared"
```
