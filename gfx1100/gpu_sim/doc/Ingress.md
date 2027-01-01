# LDS 读请求、等待和波间启动偏移

2026-12-17，RX 7900 XTX，gfx1100，wave32，单组 4 波，48 组，每组预留 64 KiB LDS。只研究读和独立计算的联合执行。没有改变生产估计。

[真机样本和冻结预测](../reports/ingress-20261217.json.xz) · [逐条回放](../reports/ingress.json) · [探针](../../hw_prob/gpu_sim_prob/ingress.py) · [实验队列](../read_queue.py) · [验收程序](../audit/ingress.py)

## 测量口径

每个面板的输入和预测先在 CPU 冻结，然后独立采集 SHADER_CYCLES 和 ATT。每种 64、192、320 轮各六次，去首样。每次先取各组各波 20 位时钟模差的中位数，跨 256 轮取配对斜率中位数。检查各次斜率和两个子区间相对偏离是否都在 5% 内。ATT 检查循环入口 PC 模 128 等于 4、六个 SE 的指令顺序和拼接完整性。每条路径保留六个 SE 各 13 轮的间隔向量。只采 SIMD 0。first_gap 是相邻两条 LDS 读间首次大于 1 tick 的位置直方图，不能推导所有波的发射间隔。

| 面板 | 窗口 | 控制量 | 不稳定数 |
| --- | ---: | --- | ---: |
| ingress-depth | 117 | 1 至 24 条读及部分排空 | 6 |
| ingress-use | 80 | 在矩阵之间移动全等待和第一次消费，与独立操作数对照 | 5 |
| ingress-phase | 64 | 时间窗外改变奇数波启动偏移 | 3 |
| ingress-confirm | 162 | 新读深度、等待值及 2 或 4 条 FP16 矩阵 | 2 |
| ingress-transfer | 144 | BF16 输入、等待前放 0 或 1 条矩阵 | 1 |

前 261 条用于辨识，先冻结了原始版本。confirm 在引入 tiered 前冻结，后续公开分析不能算盲测。transfer 在引入 tiered 后冻结。按 frozen_scores 复核当时版本，summary 和 widths 为当前版本重算。所有窗口现已公开。统计绝对误差用全部窗口，accepted 同时要求计时稳定、预测收敛和相对误差不超过 5%。按宽度、类型、指令多重集、等待阈值及启动偏移分组，不把改变工作量或消费者的序列当作候选。显著阈值 2%，并列与不稳定均不给正确分。

## 观察

- 连续 24 次 b128 读、全等待和 3 次独立矩阵，测得 486.6 sclk/轮，默认模型约 385。对应 ATT 在第 17、19、21、23 条读后出现约 10、25、31、14 tick 间隔。全等待指令前的间隔还包含计数器阻塞，不能把它与模拟事件的发射时刻直接相减。b32 和 b64 的停顿分布不同，暂时无法识别真实 FIFO 容量。
- 在完整排空之后，改变 VALU 是否依赖最后一个读，同时改变全等待的位置。部分配对发生明显漂移，仍有不稳定点。未获得独立的写回端口延迟测量。
- 启动延迟在最终屏障后、起始读钟前执行，循环中没有额外等待。逐组对 wave 1 与 0、3 与 2 的启动时钟取有符号 20 位模差。零延迟时不同窗口的中位数再取中位约 224，插入 1、4、12 条 s_nop 15 后约为 239、283、414。零点未知，不能把 224 当作真实启动间隔。仅将增量与 16、64、192 SCLK 的名义延迟对照。
- DDD M DDDDDDDD MMM 的 b128 路径零延迟约 209.61，12 条延迟约 195.04。额外三次同一可执行文件复测为 209.79、209.92、209.84 对 195.00、195.12、195.02。最后两次的延迟组未通过稳定性门槛。不同 case 的绝对 PC 和前序状态也有差异。该现象尚不能归因于初始相位。归档 repeats 保存全部额外测量。四次运行不是四组独立留出。

## 实验和限制

engine.simulate 和 create_state 的 wave_offsets 接受每个驻留波的非负整数初始时钟，只作用于启动。增量状态分叉和前缀重算保持这一配置。旧调用默认全零。回放使用名义延迟，不把实测启动时钟输入模型。

以下四种假设通过 engine.simulate 的 dispatch_experiment 显式开启。限单组四波，无 LDS 写入。默认关闭，禁止用于自动晋升。

- credit 假设一个活动请求加八对入口名额。按服务开始时间成对释放，与 lgkmcnt 完成分离。17 是观察驱动的有效假设。
- paired 在 credit 上增加按四个 SIMD 均分的双请求服务预约。假定持续公平分摊，单个请求可能与其他波的虚拟服务时间重叠。
- calendar 在 credit 上用两个竞争者约束局部双请求预约，四波通过共享端口的空闲时间段安排实际服务。保留波内顺序，不把未来已预约的槽位之前的空洞全部视为繁忙。
- tiered 独立使用已有 pair_service 约束本地入口，再由共享日历安排服务。计算转读的首笔入口采用 17 sclk 的候选余量，来自单读对照周期减去三次矩阵服务、读完成时间和一次等待。这个量可能同时包含回边或前端成本，不能视为实测端口延迟。该实验未叠加 credit。

### 144 条 BF16 新留出

| 模型 | 平均绝对相对误差 | 通过窗口 | 未收敛 | 显著对正确 / 并列或未定 / 反转 |
| --- | ---: | ---: | ---: | ---: |
| base | 8.40% | 49 | 23 | 36 / 19 / 0 |
| credit | 9.61% | 47 | 37 | 39 / 16 / 0 |
| paired | 9.55% | 56 | 0 | 49 / 5 / 1 |
| calendar | 8.81% | 48 | 25 | 38 / 16 / 1 |
| tiered | 5.52% | 60 | 35 | 41 / 14 / 0 |

tiered 的改善主要来自 b64。b128 通过数从 14/48 降至 9/48。phase 训练面板中 tiered 还有 15 个反转。paired 的排序表现较好，绝对误差反而增大。没有一种方案满足晋升条件。同 PC 复验见下节。后续需要在请求真正准备好时按时间仲裁，检验先预约未来时间槽会造成多大误差。

## 同 PC 复验

[实测归档](../reports/phase-20261217.json.xz) · [逐对报告](../reports/phase.json) · [采集](../../hw_prob/gpu_sim_prob/phase.py) · [回放](../audit/phase.py)

**更正：原先约 210 降至 195 SCLK 的现象在固定入口 PC 后没有复现。** 不能据此推导启动延迟带来的稳态收益，也没有证据断定 PC 是差异的原因。

复用 ingress-phase 的 64 个窗口，不计为新留出。两种设置共享一个可执行文件。每次检查 SHA256，运行期掩码按 0、32、32、0、0、32、32、0 排列。0 使所有波跳过延迟，32 仅让奇数波执行延迟。前两次设置分别额外采集 ATT，64 个入口 PC 逐一相等且模 128 为 4。每个入口每种设置保留 6 × 13 组间隔。无追踪长窗口按从零开始的序号 (0,1)、(3,2)、(4,5)、(7,6) 配对，报告中 relative_changes 为延迟组周期除以对照周期再减一。

复验采用描述性筛选规则，要求八次计时全部稳定，四对变化同向且各自幅度均超过 2%。这不是统计显著性检验。16 个零延迟负对照中 13 个全部稳定，48 个非零延迟窗口中 29 个全部稳定。两组均无窗口满足上述规则。不能据此排除小幅或有条件的相位影响。

| b128 窗口，12 条延迟 | 对照和延迟中位数，SCLK | 四次配对变化 | 不稳定次数 |
| --- | --- | --- | ---: |
| DDDMDDDDDDDDMMM | 210.49 / 214.33 | +2.80%、−0.32%、+1.64%、+2.18% | 3 |
| DMDDDDDDDDDDMDMM | 284.11 / 292.44 | +0.48%、+0.07%、+5.44%、+5.39% | 0 |

跨次运行时，即使零延迟对照的波间时钟差也有大幅漂移。centered_offsets 先在每次运行内用该指令模式的零延迟窗口扣除奇偶波时钟差中位数，再按上面四对取差。先对四对取中位数，再对 16 种模式取中位数，1、4、12 条延迟分别得到 7.75、32.75、169.5。用于扣除的窗口 PC 不同，且掩码改变了同一发射内前序窗口的行为。该指标只作诊断，不能据此校准启动周期。冻结预测仍使用名义延迟。后续应独立发射单个窗口并观测分波轨迹，隔离前序状态。

离线回放同 PC 复验用 `python3 -B -m gpu_sim.audit.phase replay`。复采需空闲 GPU 和独立目录。

```bash
set -e
d=$(mktemp -d)
python3 -B -m gpu_sim.audit.phase forecast --out "$d/frozen.json"
python3 -B -m hw_prob.gpu_sim_prob.phase --gpu --out "$d/phase"
python3 -B -m gpu_sim.audit.phase pack --directory "$d/phase" --frozen "$d/frozen.json" --archive "$d/phase.json.xz"
python3 -B -m gpu_sim.audit.phase replay --archive "$d/phase.json.xz" --out "$d/report.json"
```

## 离线回放

从 gfx1100 运行以下命令，不访问 GPU。

```bash
d=$(mktemp -d)
python3 -B -m gpu_sim.audit.ingress replay --out "$d/replay.json"
python3 -B -m pytest -q gpu_sim/tests/test_ingress.py
```

新测量必须使用独立目录。依次对各 panel 运行 forecast、硬件采集，然后用 pack 归档。直接复采历史面板只能检查重复性。以下命令需空闲 GPU，并按[采集约束](Implementation.md#采集约束)执行。

```bash
set -e
d=$(mktemp -d)
for panel in ingress-depth ingress-phase ingress-use ingress-confirm ingress-transfer
do
    python3 -B -m gpu_sim.audit.ingress forecast --panel "$panel" --out "$d/$panel.json"
    python3 -B -m hw_prob.gpu_sim_prob.mixed --gpu --att --ingress "$panel" --out "$d/$panel"
done
python3 -B -m gpu_sim.audit.ingress pack --directory "$d" --archive "$d/new.json.xz"
```
