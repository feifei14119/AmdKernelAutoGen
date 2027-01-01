# gpu_sim_prob

gfx1100 的 GPU 实测项目。负责收集原始观测和检查实验身份，gpu_sim 负责预测与误差评估。仅显式使用 --gpu 才会启动下列采集。先确认 RX 7900 XTX、ROCm、rocprofv3 ATT 解码库可用，GPU 空闲。一次只运行一个任务。输出必须是新目录。

[双时钟依赖链探针](OperatingPoint.md) 在同一波内记录 REALTIME 与 SHADER_CYCLES，比较不同工作点下的 VALU、LDS 和多种全局地址空间。

独立后继指令的 [Mode 2 WAR 证伪实验](WarOrder.md) 与 [带真依赖的 witness 实验](Witness.md) 分开运行。采样不能授权放宽等待。

[Mode 2 同槽覆盖与分支窗口](ReleaseWindow.md) 使用完整等待和独立槽对照，分开测量前端可见等待和整窗排空时间。

在 gfx1100 运行以下命令，按需选择其中一项。

```bash
d=$(mktemp -d)
python3 -B -m hw_prob.gpu_sim_prob residency --gpu --out "$d/residency"
python3 -B -m hw_prob.gpu_sim_prob streams --gpu --waves 12 --out "$d/streams"
python3 -B -m hw_prob.gpu_sim_prob calibrate --gpu --out "$d/calibration"
python3 -B -m hw_prob.gpu_sim_prob core --gpu --out "$d/core"
python3 -B -m hw_prob.gpu_sim_prob suite --gpu --out "$d/suite"
```

- residency 检查 51 个 LDS、VGPR 和 wave 工作点，保留 48 WGP 的峰值直方图。
- streams 配对观察同波 SHADER_CYCLES、TG 最大值和 ATT 发射偏移。支持每 TG 1、2、4、6、8、12、16 wave。calibrate 对所有波数独立复采并按序列剔除离群值。
- core 是单独选择的算子回归，不参与通用标定。对固定 prefix6 副本插桩，测量 20、36、52 步，保留无追踪和同一 CO 的 ATT 对照、REALTIME 和 shader 时钟。三种时间不可按固定倍数换算。
- suite 顺序采集三轮 residency、12 wave streams 和一组 4 波跨指令族 transfer（含 ATT）。manifest.json 保存采集源码和输出摘要。要配对预测与归档，优先使用 `python3 -B -m gpu_sim measure --gpu -o "$d/new.json.xz"`。它先冻结预测再启动 suite。

## 来源与边界

首版从 fcae645 的三个已停用项目迁移测量实现，保留 HIP、计时和观测口径。baseline/ 是当时已有的历史输入，manifest.json 保存出处和 SHA256。paths.json.xz 只含历史验证所需的静态汇编输入。att_audit.json 保存旧 ATT 模型最后一次验收摘要。历史数据不随 suite 重新标定。新增实验、测量和修订在此目录维护，不要回到已停用目录。不得覆盖历史实测或将模拟预测填作实测。

CPU 测试使用 `python3 -B -m pytest -q hw_prob/gpu_sim_prob`。

## 双缓冲候选时钟对照

从 gfx1100 运行。只接受可信、已完成离线回放与功能验证的 96×96×32 双缓冲 FP16 rcr 模板。下例 ID 前缀取自本次 predictions.json，其他包按实际内容选择。

```bash
d=$(mktemp -d)
python3 -B -m hw_prob.gpu_sim_prob.pair --gpu --att --out "$d/pair" \
  kernel_gen/gemm/result/offline/candidates/s_20b77fda5f813c1c 18fd211e d66d290d
```

每项检查源摘要、CO 和插桩前后核心循环的实际 PC、逐字机器码及 C 输出。计时桩将最后一条序言 LDS 读搬到独立代码段，回到循环入口。原始 CO 用 HIP event，插桩 CO 分别记录无追踪 SHADER_CYCLES、REALTIME 和可选 ATT。20 到 60 个 TileK，每次增加 8。report.json 保留各段斜率及重复样本，任一分段偏离拟合超过 5% 标记 nonlinear，此时不得将单一斜率作为标定值。--offsets 0 32 用两点扫描序言额外填充字节，只能做诊断。插桩会改变控制流及动态状态，即使循环 PC 相同也不能据此宣称原始 CO 加速。生产晋升仍需独立、同进程的交错配对计时。

## 独立混合循环

从 gfx1100 执行 `python3 -B -m hw_prob.gpu_sim_prob.mixed --gpu --waves 4 --att --out "$d/mixed"`。支持 1、2、4 波的独立时钟测量，ATT 仅支持 4 波。每个 TG 预留 64 KiB LDS，48 TG。D 为独立 b128 读，W 为重复源 b128 写，S 为不同源 b128 写，M 为 FP16 WMMA，G 为重复访问的全局读，V/T 为 VM/LGKM 清空，B 为屏障。读写 LDS 面板分离，VMEM 使用独立热数据。每个循环末尾清空 LGKM。16、64、40 轮各发射六次，去掉第一次，取同波 SHADER_CYCLES 的 20 位模差，使用 16 和 64 的配对斜率，40 验证线性。五次斜率或前后两段任一偏离中位数超过 5% 标为不稳定。保留原始 ticks。ATT 另起进程，按 6 SE 逐条检查第二次 dispatch 的指令与标记，记录每条指令到下一条的发射间隔中位数，单位 tick。禁止将 ATT 间隔相加当作稳态 sclk。train 用于研究模型，holdout 只验证。

### 写入排空与穿插对照

加 `--pressure` 后每组 107 个循环，分别测 64、320、192 轮，斜率分母为 256。可用 `python3 -B -m hw_prob.gpu_sim_prob.mixed --gpu --pressure --waves 4 --att --out "$d/pressure4"`，另用 1、2 波去掉 --att，指定各自的新目录。ATT 单独保留 16 轮短窗口。H 表示 vmcnt(1)，其后仍有完整 V。分别改变连续读写长度、是否等待后同步、相同或不同写源、热全局读位置、计数阈值和两条 WMMA 的插入位置。S 最多 12 条，初始化 v8 到 v55。归档 pressure-20261217.json.xz 保存各次发射的跨 wave 中位数、ATT 间隔、训练与留出标记、源码和修改前预测。没有屏障的波可以独立进入下一轮，短序列容易出现相位变化。不能据不稳定点推断唯一服务间隔。

将 --pressure 换成 --sync 可获取独立的同步对照。长窗口相同。各波数 84 项，4、8、12 次连续读或不同源写用于训练，3、7、11 次留出。后缀分别为空、T、TT、TB、TTB、TBT、TBB。所有循环仍追加公共 LGKM 等待和回边。重复等待与重复屏障分开比较。sync-20261217.json.xz 使用同样的生成文本，最初采集通过外部驱动传入该组序列，已对照三份 loops.inc 逐字验证。

### 控制 WMMA 切分及循环地址

`python3 -B -m hw_prob.gpu_sim_prob.mixed --gpu --waves 4 --cuts --att --out "$d/cuts"`。另用 --lengths 或 --odd 代替 --cuts，使用全新输出目录。三个面板要求四波及 ATT，逐 SE 检查循环首条指令 PC。对齐填充在开始读钟前。--cuts 的 12 读、9 WMMA 循环扫描 11 个内部切分点，前段放 1 或 2 条 WMMA，入口模 128 分别为 4、20、36、52 字节，交替正反序。--lengths 扫描 6、8、10、12 读和 1、3、5 条前段 WMMA。--odd 留出 7、9、11 读和 2、4 条前段 WMMA。后两者均固定入口余数 4，分别测有无 TB。长窗口和短 ATT 协议同 --pressure。仅在同一次采集、工作量、屏障、入口余数和前段矩阵数相同的条件下比较切分顺序。

### 跨指令族审计

从 gfx1100 运行 `python3 -B -m hw_prob.gpu_sim_prob.mixed --gpu --transfer --waves 4 --att --out "$d/transfer4"`。1、2 波不带 --att，分别指定新输出目录。将 --transfer 换为 --unrolled 可测主体三次展开。每组 48 段路径，沿用长时钟窗口。样本与限制见[审计报告](../../gpu_sim/doc/Generalization.md)。

## 通用标定边界

suite 使用 gfx1100-gpu-sim-prob/2，保存 transfer.json 以及独立的 streams 和 residency。[gpu_sim_validation/](gpu_sim_validation/) 内为可选历史算子夹具，包含固定源码、插桩及对应 ABI 的 host。core 和 pair 命令仅用于回归。默认采集不导入该目录，不依赖 op。dispatch 的历史空启动只覆盖三指针和六整数 ABI，不能推断其他 ABI。

calibration/ 独立拥有硬件快照、隔离出的控制实验、训练样本及 SHA256 清单。rx7900xtx.json 是迁移时按字节保留的历史硬件快照，后续不跟随算子目录变化。controls.json 提取自 baseline 的 clock_model_v1.matrix 以及 resource_v1 的独立控制，未包含整核结果。只读历史档案仍保留原始来源。

`python3 -B -m hw_prob.gpu_sim_prob.mixed --execution --gpu --waves 4 --att --out "$d/exec4"` 测 16、32、48、64 条 FP32 运算。分别复采 1、2 波时去掉 --att。单依赖链辨识延迟，8 链辨识服务间隔。训练仅含 add、mul、exp、rcp 的 1 和 8 链，max、sqrt 和 2 链全部留出。原始窗口和稳定性检查同 --pressure。标定只读 execution.json 的训练点。每次更新另建目录，不得将留出答案补入标定输入。

### 写回与随机依赖路径

沿用长窗口和同波斜率协议。在 gfx1100 运行 `python3 -B -m hw_prob.gpu_sim_prob.mixed --publication --gpu --waves 4 --att --out "$d/pub4"`。另测 1、2 波去掉 --att。每种波数 48 项，生产者为 f16、bf16 WMMA 或 FP32 add、exp，重复 1、3、5 组，随后 1 或 3 次 LDS 写。对照写源是否依赖生产者。仅 f16 和 add 的 1、5 组用于研究。其余留出，勿将差分直接解释为硬件物理写回延迟。

将 --publication 替换为 --unseen 并改用独立输出目录。固定种子 110020261217 生成 48 条非矩阵路径，覆盖随机寄存器依赖、特殊函数、LDS 读改写和热全局读。在首次消费前清空对应计数器，LDS 读写区分离。全部用于留出。先对每个 waves/pattern 保存包含公共回边的完整 source 摘要、周期与收敛标志，记录模型和 profile 摘要后再发射。四波用 ATT 对照实际指令。归档和复核见[通用性报告](../../gpu_sim/doc/Generalization.md)。公开后的序列只用于回归，下一次独立验证更换种子和依赖结构。

### 热 VMEM 的请求、返回与等待

在 gfx1100 运行 `python3 -B -m hw_prob.gpu_sim_prob.mixed --gpu --vmem --waves 4 --att --out "$d/vmem4"`，另测 1、2 波时去掉 --att。每种波数 54 条路径，b32/b64/b128 使用按宽度连续的 lane 地址，每个工作组使用独立的 32 KiB 输入区。相邻请求间隔为一个 wave 的连续字节量，各 wave 之间允许读取相同地址。初始化、预热、迭代窗口、稳定性判断和 ATT 协议同长窗口。热读为工作集假设，没有逐笔硬件命中标签。

每个宽度的训练点包含 1、2、4、8 个不同目的寄存器的连续读加 vmcnt(0)，每轮重复 1 或 4 次。用长重复辨识返回斜率，短重复检查回边敏感性。3、6 个请求、每轮重复两次全部留出，分别测试全等待、先等第一笔后消费再排空、16/48 条独立向量指令和等待后的逐笔依赖链。部分等待只消费最早的同类全局读，不对异类返回顺序做假设。每轮结束前清空 vmcnt。

在相同条件下把 --vmem 换为 --overlap，使用新的输出目录。每个波数 45 条路径。训练对照在 1 或 4 次读之前、首笔与次笔之间、全部读发射之后插入单条独立 FP32 ADD，对照为无插入。每轮重复 4 次并分别排空。1 笔读没有中间位置。留出使用 5 或 7 次读、每轮重复 3 次，覆盖逐笔穿插 MUL、29 条独立 MAX、三链归约以及只等前两笔后消费第二笔。保留失败和不稳定的斜率。辨识方法及限制见[热读报告](../../gpu_sim/doc/VMEM.md)。

### 分层工作集和请求深度

从 gfx1100 运行下列三步，在 CPU 冻结预测后启动一次 GPU 实验，最后按源文本核验并打包。输出必须全新。将 levels 换成 depth 可测长队列。

```bash
d=$(mktemp -d)
panel=levels
python3 -B -m gpu_sim.audit.traffic "$panel" --forecast "$d/forecast.json"
python3 -B -m hw_prob.gpu_sim_prob.traffic "$panel" --gpu --out "$d/sample"
python3 -B -m gpu_sim.audit.traffic "$panel" --forecast "$d/forecast.json" --samples "$d/sample/traffic.json" --archive "$d/run.json.xz"
```

每 TG 单独分配二次幂字节窗口，标量基址循环推进，步长向上取二次幂。每个 wave 访问连续独立的 lane 数据，跨 wave 分片。预热至少一圈，屏障之后读同波 SHADER_CYCLES。48、96、144 轮分别六次，丢弃初次。保留五组时钟、窗口、地址步幅、WGP ID 采样分布、源代码与摘要。WGP 分布表示分配证据，不能证明所有 TG 同时在飞。每个工作集估算命中层，不提供逐笔硬件标签。窗口有填充时有效字节数低于分配量。单 TG 的 GL1/GL2 在不同 WGP 上可能出现明显波动，验收保留所有超差点。

其他 traffic 面板使用相同的冻结、采集、打包命令，每次新建 d。share 测 1 至 16 波，48/96 TG。roof 测 GL2 假设下的分布式大突发。stores 测 b32/b128 独立写，duplex 比较独立写、交替读写和等待后复制。joint 测 FP16 联合路径，transfer_mix 用 BF16 和未见波数、深度检验，confirm 是纯留出的 2/6 波、5/7 笔读写复验。各面板以 spec.lo、2 倍、3 倍为实际迭代次数，长耗时配置缩短窗口以降低绕回风险。原始 ticks 和构建文件保存在各自输出目录。归档为逐次聚合时钟，包含原始输出的摘要。

针对本地刚生成的 joint 实验另行运行 `python3 -B -m hw_prob.gpu_sim_prob.traffic_att --gpu --sample "$d/sample" --out "$d/att"`。它使用该目录的可执行文件，核对其摘要后单独追踪四波四读的 GL0/DRAM 八个窗口，逐 SE 比较时钟标记内的全部 opcode。HW_ID 读取不作为 shader 时钟。ATT 用于核对动态路径，计时仍取无追踪进程。

重建标定数据时仅取 depth、share、roof、stores、duplex 的 train 行，每行只存 spec、points 和 peak_waves，按采集顺序保存到 calibration 对应面板的 JSON 列表中。更新 manifest.json 的文件 SHA256，复核实测、拟合与留出之间的隔离。新版本另立归档并冻结新测试结构。仅重新跑已有留出不构成新盲测。

### LDS、等待与屏障的联合窗口

在 gfx1100 运行 `python3 -B -m hw_prob.gpu_sim_prob.mixed --gpu --waves 4 --lds-sync drain --out "$d/drain"`。一次一组，新建目录。固定四波、48 TG、每 TG 64 KiB，按数据宽度连续对齐寻址，读写区间分离。drain、join、compute 用于研究，reserve、challenge、cascade 分别验证未见的长度与顺序、矩阵交错和连续两次同步。冻结预测后再采验证组。每项使用 64、192、320 轮同波 SHADER_CYCLES，保留 5 次重复及线性检查。标记 r/w 表示读写，T 完全等待、P 等到剩余请求上限为首批长度的一半向下取整、B 屏障、A 八条独立标量工作、C 两个反方向请求、M 一次独立矩阵运算。每次回边前另有统一的 lgkmcnt(0)。所有请求使用独立内存与寄存器，不以屏障替代数据可见性证明。样本只约束这些循环的稳态间隔。

后续配对组为 relay / interlock、handoff / threshold、overlap_sync / restart、switch / ordering。Q 表示 lgkmcnt(1)。这些组同样固定为 4 波，附加 `--att`，分别保留无追踪的 shader 时钟与追踪进程的指令发射间距。用 [模拟器验收说明](../../gpu_sim/doc/LDSSync.md) 中的命令回放。目前全部组都已公开。

复测示例从 gfx1100 运行。先在两个模型版本下对同一窗口分别冻结预测，明确前缀，确认 GPU 空闲再运行采集段。每次使用新的目录。示例中的两次预测若使用同一个版本，只能检查重复性。

```bash
d=$(mktemp -d)
python3 -B -m gpu_sim.audit.lds_sync forecast --blind --directory "$d" --after before-
python3 -B -m gpu_sim.audit.lds_sync forecast --blind --directory "$d" --after after-
for name in switch ordering; do
    python3 -B -m hw_prob.gpu_sim_prob.mixed --gpu --waves 4 --att --lds-sync "$name" --out "$d/$name" || break
done
python3 -B -m gpu_sim.audit.lds_sync pack --blind --directory "$d" --before before- --after after- --archive "$d/result.json.xz"
python3 -B -m gpu_sim.audit.lds_sync replay --blind --archive "$d/result.json.xz"
```

### 读请求分派与矩阵交错

在 gfx1100 运行 `python3 -B -m hw_prob.gpu_sim_prob.mixed --dispatch dispatch-depth --gpu --waves 4 --att --out "$d/depth"`。五个面板共用长窗口协议、入口 PC 模 128 等于 4、独立 LDS 初始化及连续 lane 地址。先由 gpu_sim 冻结预测，再采集。按次串行使用全新目录。

- dispatch-depth 测 1 至 12 条 b32、b64、b128 读和不同计算长度，还包含两段等长读。
- dispatch 控制读总量、分段、宽度及独立标量插入。两者用于提出假设。
- dispatch-transfer 以独立向量运算、热全局读、不同的三段读检验迁移。
- dispatch-blind 使用 BF16 输入、不同的读请求总量和前段矩阵数量。后两个面板首次采集后只能作公开回归。

D 是连续地址读，M 是独立累加器，s、v、g 分别为 SALU、VALU 和热 VMEM。g 有独立完整 VM 排空。只用无追踪同波斜率估计间隔，用 ATT 检查指令、PC 和发射位置。所有测试受 4 波单组和当前地址布局限制。

第五个面板 dispatch-confirm 独立改变三段 BF16 矩阵的分配，包含 10 或 11 次 b64/b128 读，104 条留出路径。预测对应的源码、原始计时和摘要见[分派实验记录](../../gpu_sim/doc/Dispatch.md)。

### LDS 请求入口、部分等待和启动偏移

在 gfx1100 目录使用 `python3 -B -m hw_prob.gpu_sim_prob.mixed --ingress ingress-depth --gpu --waves 4 --att --out "$d/ingress-depth"`。所有 ingress 面板均复用长窗口测量。每个 case 的 ticks 前半区为逐波耗时，后半区为逐波起始时钟。保留 6 个 SE 各 13 个循环的完整发射间隔向量，单位为 ATT tick。SIMD 0 的追踪不能当作四个 SIMD 的同时观测。

- ingress-depth 以 1 到 24 次连续读，改变 b32/b64/b128、全等待和部分等待。部分等待后只执行独立矩阵指令，末尾总是完整排空。
- ingress-use 在四条矩阵指令的不同位置插入全等待和 VALU。C 使用最后一次加载的数据，I 使用独立输入。两者寄存器不同，不能当成可替换的排程。
- ingress-phase 使用完全相同的计时循环，奇数 wave 在读钟之前执行 0、1、4 或 12 条 s_nop 15。指令对齐填充放在最终屏障前。逐组计算相邻奇偶波时钟的 20 位有符号模差，保存 10%、50%、90% 分位数。只比较相对零延迟对照的变化，不能假定不同 SIMD 时钟零点相同。

ingress-confirm 使用不同的奇数读长度、2 或 4 条 FP16 WMMA 和新等待阈值。ingress-transfer 另用 BF16，在等待两侧移动一条独立矩阵指令。采集前运行 `python3 -B -m gpu_sim.audit.ingress forecast --panel "$panel" --out "$d/$panel.json"`。先后两次冻结版本不同，详见[队列实验](../../gpu_sim/doc/Ingress.md)。

同一入口 PC 下复验启动延迟用 `python3 -B -m hw_prob.gpu_sim_prob.phase --gpu --out "$d/phase"`。该命令编译一次，在同一可执行文件上交替使用运行期掩码 0 和 32，采八次长窗口，并分别用 ATT 检查两种配置的入口和指令序列。保留全部不稳定样本。不要跨次直接相减不同 SIMD 的原始时钟来确定硬件延迟。冻结、归档、离线回放与结果见[同 PC 复验](../../gpu_sim/doc/Ingress.md#同-pc-复验)。

指令排序的等工作量面板用 mixed 的 `--scheduling` 或 `--scheduling-confirm`，配合 `--gpu --att`。每个面板 6 组各 12 条路径，采集之前先用 asm_opt.test.fidelity 冻结预测。两批现已公开，只可用作回归。流程与数据见[分层验收](../../asm_opt/doc/Fidelity.md)。

## 调度模式对照

在 gfx1100 目录执行 `python3 -B -m hw_prob.gpu_sim_prob scheduling --gpu --out /tmp/scheduling-run`，使用新的输出目录。先由四个 wave 的所有 lane 验证 SCHED_MODE 依次读回 0、2、1、0。Mode 1 仅在排空后的标量读回测试中短暂开启。随后单 wave 轮换 21 项，每项预热两次，再取 31 个样本的中位数。每个样本连续执行 64 个包，单位为 SCLK/包。

[数据](calibration/scheduling.json)中 `isolated_drain_interval` 是单 VALU 加 VA_VDST 清零等待的间隔。仅这三项用于标定。其余 18 项按 rows 外层、columns 内层排列，分别测默认、Mode 2、Mode 2 强制排空。DS 地址与数据寄存器独立，最后等待 lgkmcnt(0)。这些是回归对照，不能代表任意地址、负载、占用率或整个 kernel 的加速比。见[限制与复现](../../doc/architecture.md#汇编调度模式与数据依赖)。

### VA_VDST 部分等待

scheduling 还输出 `partial4_vector_trans_matrix_limits_0_to_4`，每组四条同类计算指令，后接阈值从 0 到 4 的等待及一次独立 LDS 读。按 ADD、EXP、WMMA 排列，每行五个 SCLK/包中位数。[三次复测](regression/depctr/)中 WMMA 阈值 0、1、2 约为 191、155、140 拍，继续增大无稳定收益。该实验只说明计数等待的代价，不包含存在数据冒险的地址或输入，不能用于证明消费者可安全读写某个特定 VGPR。

### VA_VDST 双目的可见性

在 gfx1100 下运行 `python3 -B -m hw_prob.gpu_sim_prob retirement --gpu --out /tmp/va-pairs`。ADD、EXP、WMMA 的九种有序组合，每项单 wave，独立的向量目的寄存器，八个发射间隔/采样延迟组合，阈值 0、1、2。每次用同一条 ds_store_2addr_b32 对两个结果取样，仅向各 lane 私有的固定 LDS 区域写入可能未就绪的数据，地址始终先排空。每次采样后排空并恢复默认模式。非零阈值的故意冒险仅用于隔离诊断，严禁复制到生产代码。

[RX 7900 XTX 记录](regression/retirement/pairs.json)的字段按 lane 计数，各行 81 wave × 32。first_only 表示只有先发指令的数据与同次零等待对照相同，second_only 则相反。EXP 后 ADD 出现后发先可见，符合手册 TRANS32 可乱序的说明。其他组合未见反例并不能证明 FIFO，特别是两个操作都已完成时无法确定先后。这是写回可见性的观测，不能确定硬件减计数的精确时刻，不能证明源读取释放。

### VALU 源释放诊断

在 gfx1100 下运行 `python3 -B -m hw_prob.gpu_sim_prob release --gpu --out "$d/release"`。仅作诊断，故意在 Mode 2 中用私有 LDS 零值覆盖可能仍在读取的输入，地址始终就绪。覆盖 WMMA A/B/C 的高低半组、32/128 位 LDS 返回，以及普通 VALU、TRANS 对照。矩阵输入为全一，累加初值 1，要求全部八个 FP32 输出为 17。每项 41 次，一波或四波。gap 表示插入的 NOP 周期，另设独立后发矩阵，limit=-1 表示无等待。median 包括发射到读取发出后的时钟开销，不能直接推算读源周期。

[原始观测](regression/release/release.json) 共 420 个条件。140 个全排空对照无错；未等待和计数 1 都存在错算，包含矩阵三个来源。bad_lanes 是 lane 次数，不是独立试验次数。零错误仅表示未观察到反例。禁止按间隔猜测安全或把探针的错误注入用于生产。

## Mode 2 矩阵指令的操作数布局

在 gfx1100 目录运行 `python3 -B -m hw_prob.gpu_sim_prob operand_layout --gpu --out 新目录`。默认 48 TG、每组四个 wave、64 KiB 动态 LDS。可另选 1 或 2 wave，不能直接沿用四 wave 的数据。目标是测量指令本身的持续累加吞吐。源为 FP16 全 1，目的为 FP32 真实累加，计时前后排空 VA_VDST。计时后返回编译器默认模式，每个 lane 校验所有累加寄存器等于 16 × 圈数 × 每圈指令数 / 链数。任一错误拒绝整次采集。

按 TG 取最慢 wave，再跨 TG 取中位数。计时单位为 HW_REG_SHADER_CYCLES 的 GFX SCLK。首份预热，另五份分别取 64 和 320 圈差分斜率，报告中位数及极差。192 圈仅检查线性插值，holdout 单位为整段 SCLK。三次独立采集见 [原始摘要](regression/operand_layout/manifest.json)，保留每次源码、生成物及采样摘要，完整逐波计时在运行目录。

RX 7900 XTX 测得结果如下。四条独立累加链的 64 种操作数起始寄存器模 4 组合中，按三次中位数取整，有 8 种 32 拍、48 种 33 拍、8 种 34 拍。整体平移保持分组。六条链且每轮轮换三个和四个源向量的独立验证面板，64 种取整结果全部一致。单链单独检查。个别短包单次偏差超过半拍，禁止把单次低值解释为超峰值。

这是特定指令、调度模式与驻留条件的吞吐证据。寄存器布局与吞吐的关联可重复，物理端口及冲突机制尚未辨识。不能将这些数据当作依赖延迟、混排或异构队列实测，更不能推导出带访存的算子也达到峰值。

### Mode 2 连续发射与排空摊销

在 gfx1100 运行 `python3 -B -m hw_prob.gpu_sim_prob drain --gpu --out "$d/drain"`。固定使用单 TG，1 和 4 wave 同批交错，独立于 scheduling，计时体只使用 Mode 2。每个 case 的同一段机器码先热身两遍，最后一遍计时。静态核对所有计时指令、模式切换和读钟边界。启动前检查设备，运行后检查每个 lane 的模式、结果、样本标记和同波时钟一致性。

分别测 FP32 加、TRANS 指数和 FP16 矩阵累加。改变目标寄存器轮转数和基址余数。矩阵是独立累加链，普通向量和 TRANS 重写目的寄存器，源操作数固定，各管线的依赖条件不同。同一条件下发射 48、96、144 条算术指令，按每 1、2、3、4、6、8、12、16、24 条完整排空 VA_VDST，并与只在末尾排空一次（group=0）对比。读钟区间内无分支。每组保留 35 次原始观测，前 4 次只热身。ticks 每行是重复号、case 序号、波数，后接逐 wave 的 SCLK、模式、错误码、样本标记。drain.json 保存原始文件摘要、逐 TG 最慢波的中位数和 10/90 分位数。

`tail_only_slope` 由两端长度的末尾排空对照求差，单位为 SCLK/指令。中间长度只检查线性误差。固定长度与重复号，用分组时间减去对照，除以多出的排空次数得到 `extra_per_drain`。加回稳态斜率得到 `effective_interval`。比较每条都排空与稀疏排空的分布、长度、布局及波数差异，再判断单次排空的开销能否外推。计入等待的发射、可能的停顿及布局效应，不能直接解释为退休延迟。探针无法证明跨管线顺序、寄存器覆盖安全或部分等待合法性。结果不自动写入模型。

### 排空后的读取与首次使用

在 gfx1100 目录执行。第一条命令只做交叉编译与反汇编校验。真机空闲且获得独占窗口后再执行第二条，使用新目录。

```bash
d=$(mktemp -d)
python3 -B -c 'import sys,pathlib; from hw_prob.gpu_sim_prob.exposure import compile_probe; print(compile_probe(pathlib.Path(sys.argv[1])))' "$d"
python3 -B -m hw_prob.gpu_sim_prob exposure --gpu --out "$d/run"
```

- 同一 TG 分别发 1、2、4、8 个 wave。每个 wave 用 20 位 SHADER_CYCLES 计时。Mode 2 入口排空，计时前同步，时窗内顺序是可选前驱、前驱完整 VA_VDST 排空、可选读取、独立工作、完整 S_WAITCNT、消费者、完整 VA_VDST 排空。无前驱时同时去掉其排空。前驱区分 distinct（不复用）与 reuse（读取覆盖前驱读过的 VGPR）。消费者、前驱和独立工作用同一类指令，分别实验 FP16 WMMA、FP32 ADD、FP32 EXP。独立工作轮换四组目的，矩阵是四条累加链。单次读取 DS 或 GLOBAL 的 32、64、128 位。无读取对照保持消费者和等待不变，使用预置源。普通向量和 TRANS 首用最低字，矩阵按实际返回宽度使用，所有返回字在时窗外另行验证。
- 441 份独立程序，反汇编按时窗逐条比对。每次发射执行相同指令流三次，前两次预热，只返回第三次。GLOBAL 热组预读同一地址，轮换组预读另一页，第三次从 256 MiB 数组中取本次实验此前未测过的 4 KiB 槽，槽位打乱且不重复。两组最后一次使用相同输入值。数组初始化可能留存缓存，首次访问还可能受 TLB、映射和预取影响。未测缓存命中和实际带宽，不能宣称特定层次的命中或未命中。DS 组按 lane 连续寻址并初始化，读取前先等待写完。每次遍历交错顺序，27 次遍历中前 3 次只热身。共 68,040 次单 TG 发射，不能外推到全卡并发。
- 逐 lane 检验模式、所有载入字、前驱、四条独立链和消费者的全部目的位、样本标记及同 wave 时钟一致性。输入在全零和 0x40800000 之间交替，后者按 FP16 为 (0, 2.25)，按 FP32 为 4。每行原始 ticks 是遍历号、程序序号、wave 数、轮换位、页号，随后每 wave 四个整数表示时钟差、模式、错误掩码和标记。程序序号对应 exposure.json 的 profiles。任何重复、缺项、越界或结果不符都拒绝。时钟按 20 位取模，拒绝零或超过半量程的观测，不能排除异常长暂停导致整圈回绕。
- 同遍历同条件配对，每个 TG 取最慢 wave 的时窗周期，保留中位数和 10/90 分位数。记有读取和无读取为 R(g)、C(g)，g 是独立指令条数。excess = R(g) − C(g)，independent_ticks = C(g) − C(0)，hidden = excess(0) − excess(g)。保留负值。reuse_contrast 是复用与不复用的 excess 差，rotation_contrast 是轮换与热地址 R(g) 差。差值包含发射、等待、争用、数据值及程序布局差异，无法单独识别哪一拍可以发射读取、数据何时退休或物理队列深度。
- bracket 是本组已测网格上的经验区间。每个 g 用对照 C(g) 的 p90−p10 作为当组波动范围。excess 的 p10 超过范围记 visible，p10 到 p90 全部落在正负范围内记 within_control_spread，其他记 uncertain。记录最后一个可见和第一个分辨不出的工作量，缺端记 null，顺序倒置标 reversed 并保留全部反例。该区间不作插值或强制单调，也不等同于统计置信区间。没有显著差异不能证明完全掩盖。
- measured 仅包括时钟、输出及其统计量。无前驱的零工作量 excess 可用于对照普通读取的可见成本，带排空的零工作量 excess 可用于检验额外暴露的假说，两者都不能当成通用指令延迟下限。当前没有自动更新 gpu_sim 物理参数、过滤其他指令流或推导特定工作负载效率的用途。

### Mode 2 独立读取边际斜率

在 gfx1100 运行 `python3 -B -m hw_prob.gpu_sim_prob marginal --gpu --out 新目录`。和 exposure 共用派发、载入和原始样本格式。384 份计时体、57024 次单 TG 派发（每份 1/2/4/8 波，GLOBAL 另有一次换页），时间取同 TG 最慢波。每个程序预执行两遍再计第三遍。测量顺序在重复内打乱，丢弃前 3 次，保留 24 次。每个返回目标都不同，所有字预填哨兵，在计时外核验每个 lane 的返回、四条计算链终值、模式和 nonce。时窗内无分支，末尾统一 S_WAITCNT 和 VA_VDST 清零，内部无等待。

每个读取配一段固定量的独立算术。FP32 ADD 配 8 或 32 条，EXP 配 2 或 8 条，FP16 矩阵配 1 或 2 条并改变源和目的基址模 4 布局。每次集中 1 或 2 个读取再执行对应计算。每个 lane 在同一派发中反复读取同一地址，LDS 与 GLOBAL 各 32/64/128 位。GLOBAL 的 rotating 仅最后一遍更换到新的页，不能视为每条访问冷缓存。一次循环内不覆盖返回寄存器，不能用本实验估计寄存器复用的排空代价。

每组分别重复 4、8、12 个读取及对应计算。对照为等量纯算术和用 s_nop 0 逐条替代读取。先在同重复号内对各长度求差，再用两端差除 8 得每个新增读取的边际 SCLK。报告两段斜率、截距和中点相对两端均值的残差。以 extra_vs_arithmetic 判断新增成本，extra_vs_nop 及 nop_vs_arithmetic 区分通常发射开销。若同等算术节拍下，新增成本随布局、宽度或波数变化，或中点残差明显，则常数模型不足。即使斜率接近 1，也没有排除队列、指令抓取、尾部排空和返回写回，不可直接作为硬件下界或筛选门槛。

### Mode 2 独立标量与读取交换

这组独立实验检验把读取后的算术恢复时限与计算服务重叠的假设。每组包含 3 或 4 条 64 位 LDS 或 GLOBAL 读取、一段 2、8 或 30 条不依赖向量寄存器的标量移动，以及固定量的普通向量、TRANS 或矩阵指令。只改变标量段紧邻读段之前或之后的位置。每个读取的返回目的互不重叠，所有计算目的和读取字在计时外核验。计时段没有中间等待，末尾等待内存和向量清零。每个计时体含 1、2 或 3 个组。按同重复号的最慢波求前置减后置，再计算第 3 组与第 1 组的差除 2 作为每新增一组的边际，另记中点残差。共 216 份计时体，34992 次单 TG 派发。

在 gfx1100 先执行 `python3 -B -m gpu_sim.audit.scalar_gap -o "$d/frozen.json"`，将 SHA256 固定到记录。然后在 GPU 空闲时依次执行 `python3 -B -m hw_prob.gpu_sim_prob handoff --gpu --out "$d/run1"`，按需另用 run2、run3。最后执行 `python3 -B -m gpu_sim.audit.scalar_gap --frozen "$d/frozen.json" "$d/run1" "$d/run2" "$d/run3" -o "$d/check.json"`。只比较单 TG、1/2/4 波的本地和预热条件，8 波及换页保留作诊断。对照两引擎预测差别，尤其检查同等标量指令数调整位置后，是否会被前端队列隐藏。即使均值接近也要检查各长度差值、方向和中点残差。引用过的样本不再视为盲测。

### Mode 2 标量写与访存的独立对照

scalar_window 单次对照在读钟之后先执行 12 条 s_nop 0，排除读钟写标量寄存器的影响。把一条标量指令与同位置 NOP 对比，间隔 0、2、5、6、7、8、10 条 NOP 后用同一源地址发一次 32 位 LDS 或 GLOBAL。分开测试仅写 SCC、常数源近端及远端写入、寄存器源、真实 RAW、自不同或相同 SGPR bank 的两个源。真实 RAW 对地址低 32 位执行恒等移动。时窗内不发向量算术。混合流用另一组寄存器源和每组单条读取，每组 1、5、37 条标量指令在读前或读后，固定其他计算，比较 4、8、12 组。两组都逐字核对返回值和运算结果。

在 gfx1100 先执行 `python3 -B -m gpu_sim.audit.scalar_window -o "$d/frozen.json"`，保存摘要。然后执行 `python3 -B -m hw_prob.gpu_sim_prob scalar_window --gpu --out "$d/run1"`，每次使用新目录。最后用 `python3 -B -m gpu_sim.audit.scalar_window --frozen "$d/frozen.json" "$d/run1" "$d/run2" "$d/run3" -o "$d/check.json"` 比较。每批有 220 个计时体，35640 次单 TG 派发。只对比 1、2、4 波的 LDS 和预热 GLOBAL，保留换页与 8 波的原始样本。孤立差值是相对 NOP 的 SCLK，混合差值是读前减读后的每组边际 SCLK。请另看各长度的差值和噪声范围。

### 独立请求串中的完整 VA 排空

在 gfx1100 执行 `python3 -B -m hw_prob.gpu_sim_prob mixed_drain --gpu --out "$d/run1"`，独立重复三次。先冻结程序和对照假设，再查看任何样本。检验的问题是纯算术测得的额外排空成本在混排时是否仍然可见，尤其是同一组指令中将等待放在读之前或之后是否会有不同结果。

每个计时体包含 1、2 或 3 组，每组先发 1 或 4 个独立 b128 读取，再发 4、12 或 24 个向量、TRANS 或矩阵操作。按组间不加额外等待、在下一组读之前加完整 VA 等待、在下一组读之后加完整 VA 等待三种顺序比较。末尾统一等待内存和 VA 完成。读取目的独立，计算不消费这些值，计时外逐字检查全部结果。没有从真实依赖上删除任何等待。编译后逐条检查计时代码、入口对齐和 Mode 2。每个配置使用 1 个 TG，1、2、4、8 个 wave，分别报告本地、预热全局和轮换页面。8 wave 和换页不用于标定本地纯计算。

每次重复取最慢波，用新增内部排空与同长度无内部排空的计时差形成配对。单组时三条路径机器指令相同，作为零对照。三组与单组差分再除 2，得到每次新增完整排空的边际，同时检查两组的中点残差。总计 324 个计时体和 432 个对比条件。

事前假设为四波、矩阵模四起点 (0,1,2)、本地或预热全局下，如果每次额外完整排空都独立暴露，其斜率应与纯算术探针约 19 拍一致。以三批斜率中位数对比，偏离超过 1 拍时报告对应条件、两种位置及残差。即使某些条件吻合，也不能据此断言硬件保证、外推到依赖读取、多个工作组或使用部分 VA 等待。

## 同类型后继能否保护早先读者的源

[独立后继反例搜索](WarOrder.md)分别比较完整等待、部分等待和省略等待，覆盖普通向量、超越函数和矩阵运算，支持原地累加与只读输入共享。使用独立 GPU 锁。测量旨在发现违反前提或实现的反例，不可把零错误推出任意指令的退休有序性。

### 临时标准档与自动档交错采集

在 gfx1100 目录只读查询 `python3 -m clock_control --pci 0000:03:00.0`。
确认设备空闲、HIP 设备 0 和 BDF 相同，按驱动报告的标准值显式运行
`python3 -m hw_prob.gpu_sim_prob clock_pair --gpu --pci 0000:03:00.0 --standard-mhz 1904 --out /tmp/new-panel`。
[调频限制与恢复](../../clock_control/README.md) 同样适用。单次编译，按标准、自动、自动、标准、标准、自动独立启动六次。前四次用于构造范围，最后两次检验重复性。每次保留原始窗口、开始和结束时的异步时钟及状态、释放记录、源和二进制摘要。中断的面板不可用于建模。旧 operating_point 的格式和代码不变。

[首次面板](baseline/clock_pair) 使用同一块 Navi 31。采集前核对无计算进程，采集后确认恢复 auto。部分空闲唤醒时 busy 读数仍达 100%，不据此推断有效工作量。驱动 STANDARD 会同时影响多个时钟域，异步快照仅作背景。该次由人工预检 BDF，随后入口增加了自动预检。

[第二套](baseline/clock_repeat) 用于检查重现性并排查计时量化。[第三套](baseline/clock_final) 在冻结双档诊断实现后采集。三套均单独编译，套内复用二进制，独立启动六次。所有窗口包含未通过筛选的数据。两套追加采集使用了自动 HIP BDF 预检。三套完成后均只读确认 auto、状态 0。

### WMMA 满吞吐服务周期

在 gfx1100 运行 `python3 -B -m hw_prob.gpu_sim_prob matrix_service --waves 4 --gpu --out /tmp/new-matrix`。允许 1、2、4 wave/TG。独立 Mode 2 FP16 和 BF16 输入、FP32 累加。每次派发 48 组，保留全部波的 SHADER_CYCLES 与累加器错误掩码，最后排空 VA_VDST，逐项检查输出。复用 operand_layout 生成器，覆盖 1、2、4、8 条累加链和 16 种相对寄存器布局。每轮 16 条，操作总数按 64、128、256、512、1024 递增递减交替。第 0 组预备，后 6 组各取 48 个组内最慢波的中位周期。端点差除以 960，三个中间长度验证线性。重复斜率全距和中间点残差分别限 2%。

[诊断面板](baseline/matrix_service) 分 AUTO 和临时 STANDARD 1904 两次独立进程采集，目录标识请求策略，未锁定三域。按数据类型和波数分别取四链固定源完整布局中的最小稳定服务周期，跨两次取中位数。八链旋转源独立检查，四个最小值偏离须在 1% 内。不能把最优布局的服务周期当作单指令依赖延迟，或反过来按慢布局抬高效率。仅为该设备的诊断参考，不写入默认硬件档案。原始矩阵和清单逐批回放。

## 等工作量的异构控制实验

在 gfx1100 下先检查设备与 AUTO 档位。下列操作使用新目录，冻结预测后串行真机采集。热读使用 GL0 假设。各组内操作数、计算和读取量相同，改变顺序、依赖链、驻留波数，对照 TRANS、VALU、SALU 和可选的全局读取。仅用于回归，不得用固定差值更新硬件参数。

```bash
d=$(mktemp -d)
clock_control/clock.sh status > "$d/clocks.json"
python3 -B -m gpu_sim.audit.diversity --freeze "$d"
for w in 1 2 4; do
  python3 -B -m hw_prob.gpu_sim_prob.mixed --gpu --diversity --waves "$w" --out "$d/w$w"
done
python3 -B -m gpu_sim.audit.diversity --pack "$d" --archive "$d/check.json.xz"
```

只读重放用 `python3 -B -m gpu_sim.audit.diversity`。用 `python3 -B -m gpu_sim.audit.isolation` 分开统计九个 traffic 面板的配置、指令体、寄存器读写结构和执行单元集合重合。读写结构忽略物理寄存器号与地址常量，合并完全相同的重复体，不证明地址别名、任意展开等价或不同排列的图同构。相同结构改变启动参数只验证参数迁移。

[ATT 解码窗口、读钟扰动与等待位置对照](AttWindows.md)

## LDS 与 VMEM 逐条读取

[读取反压和 Bank 步长实验](ReadPressure.md)包含独立长串、单读完成和无追踪前缀读钟。真实算子夹具集中在 [gpu_sim_validation](gpu_sim_validation/README.md)，regression 保留硬件专项回归。

### Wave32 写请求与 LDS 重叠

在 gfx1100 目录运行 `python3 -m hw_prob.gpu_sim_prob.traffic write_stream --gpu --out /tmp/stream`，
再用 `python3 -m hw_prob.gpu_sim_prob.write_stream /tmp/stream/traffic.json /tmp/stream.json` 导出。
沿用 traffic 的 shader cycle 三点斜率与 5% 稳定性检查，独立标定不改变频率。
每个 TG 1 MiB 地址窗口，8 个 TG，连续、偏移一个元素和分段三种访问，4/8/16 B 每 lane。
每轮发射 N 条 Store 后排空 VS，另有逐条穿插 DS 写读及逐次等待的两个对照。
训练用 1/4/8/16 wave，N=1/4/16，分段长度 8。留出 2/6 wave，N=3/7，分段长度 16。
窗口名 GL2 不证明命中层级。观测含回边和排空，不测外部可见性或物理队列容量。

### Mode 2 地址与 wave 状态诊断

从 gfx1100 根目录运行 `python3 -B -m hw_prob.gpu_sim_prob.mode_state /tmp/state-offline`，使用新的目录。编译后逐条核对指令、资源描述符和 metadata，同一组内两段机器码只允许入口模式立即数 0 与 2 不同。按硬件探针准入要求确认 AUTO 与 GPU 独占后，使用另一新目录追加 `--gpu`。每批准备输入前等待 5 ms，批内连续派发 256 次，各模式 128 次，批间交换顺序。这里仅检查状态，不发布计时成绩。

每次派发使用 64 个双 wave 工作组，每 lane 独立记录原始地址、模式、硬件越界位与读数。主机保留整批的独立派发槽，按派发、组和线程顺序报告首个异常。clean 与 reuse 各 32 批。reuse 每次另做 16 轮地址 RAW、返回寄存器 WAR 和 WAW，重写前完整等待 VA，读取结果前等待 VM。禁止真机运行删除等待的变体。unaligned 单独一批，只在第二个 wave 注入 4 字节偏移，保留错位地址，实际加载前向下对齐。outside 单独一批，在第二个 wave 注入超出 1024 字节 SRD 的偏移，要求回零且硬件越界位置位。所有 wave 无分支到达同一屏障后才写出记录。

检查每组的 run.log 和 kernel.log。内核日志缺失、未复现或仅有同时间事件都不能证明驱动抢占或上下文恢复是否导致原故障。该诊断不放宽生产入口约束。

## 混合发射和部分等待

`issue_pairs` 只使用 ISA 和寄存器资源。等工作量的四个成员比较先算后读、
发读后计算、部分等待后首次消费和分段交错。三种流量为 LDS、全局读取和两者
混合，每种均配 TRANS、SALU、VALU 及相应等待。每个启用的读队列先发出
N 个 B128 请求，等到计数 N-1 后只允许消费首项，余项在计数清零后消费。
每组 48 个 TG，每 TG 使用 64 KiB LDS 和 1、2 或 4 个 wave32。
地址为每 lane 16 字节，每 TG 全局段 32 KiB，LDS 请求间隔 2048 字节，
全局请求间隔 512 字节。多波可能重用全局地址，未证明缓存命中层或各 WGP 的并发。

对照每个队列 2 次读取、1 条累加链，留出为 3 次读取配 2 链和 4 次读取配
4 链。保持分组，禁止用赢家或实测周期挑选测试模式。按 64、320、192 圈采集，
每种舍去第一个样本，用随后 5 次配对斜率的中位数。全体斜率和分段斜率需在
中位数的 5% 内。每个波数组使用 AUTO，输入准备前额外等待 5 ms，预热 128 次。
自动调频可能影响次序。

```bash
cd gfx1100
d=$(mktemp -d)
python3 -B -m gpu_sim.audit.issue_pairs --freeze "$d"
# 仅在获准独占设备后执行下一行，采集入口会检查 AUTO 并记录时钟状态。
python3 -B -m gpu_sim.audit.issue_pairs --gpu "$d"
python3 -B -m gpu_sim.audit.issue_report --pack "$d" --archive "$d/issue.json.xz" --costs
```

已归档面板只供回归。离线回放和误剪率定义见[模拟器记录](../../gpu_sim/README.md#cpu-预排序及独立留出)。

追加 `--store-reuse` 可单独检查缓冲区写出的地址源 WAR。每组 32 批，独立的同尺寸输出槽按线程编号寻址。发出 B128 写请求后将地址寄存器异或 16，若新值错误地用于先前写出，相邻线程的记录会互换。store_auto 依赖硬件源读取保护，store_vsrc 在改写地址前显式执行 `s_waitcnt_depctr depctr_vm_vsrc(0)`。核验两段机器码除该条 BF88FF83 外一致，两者最后都排空 VS。VM_VSRC 表示源寄存器已被读取，不能替代确认写请求完成的 VS 等待。
