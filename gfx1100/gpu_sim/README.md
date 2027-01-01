# gfx1100 GPU 微架构模拟器

适用范围为 RX 7900 XTX、wave32、WGP 模式。输入 ISA、资源、访存地址和显式执行路径，模拟器估计驻留上界、指令事件和稳态周期。硬件观测由 [gpu_sim_prob](../hw_prob/gpu_sim_prob/README.md) 提供。[asm_opt](../asm_opt/AGENTS.md) 负责构造和搜索排程，算子插件负责语义、证明与实测。模型无法证明变换安全、结果正确或候选应当晋升。

**验收状态**　2026-12-27 离线重放通过 56 项通用门槛中的 6 项，详见[验收记录](doc/Implementation.md#当前验收)。指定条件下的驻留和纯流控制组通过。混排、跨族迁移和排序仍有失败项。通过门槛的比例不能当成预测准确率。

## 按任务选择入口

|任务|入口和限制|
|---|---|
|资源与依赖下界|[资源输入](examples/residency.json)、[操作 DAG](examples/design.json)、[纯流](examples/stream.json)。字段、单位和计算见[设计文档](doc/DesignDoc.md#输入契约)|
|完整路径分析|[显式路径](examples/core.json)、[历史模拟时间线](reports/prefix6.html)、[实测发射偏移](examples/att.json)。模拟时间线和实测 ATT 使用不同单位|
|比较既有排列|[批量输入](examples/batch.json)、[增量状态](#增量模拟与排程边界)、[快速估时](fast/__init__.py)。只有收敛且允许建议排名的结果进入 order，所有条目留在 retained|
|硬件辨识与复核|[候选假设](examples/identify.json)、[通用验收](doc/Implementation.md#当前验收)、[跨指令族审计](doc/Generalization.md)、[历史算子对照](../kernel_gen/gemm/peekperf_regression/history/experiments/offline_pair/Paired.md)。历史算子验收在算子目录单独运行|
|存储和同步|[VMEM](doc/VMEM.md)、[联合路径](examples/traffic.json)、[LDS 与屏障](doc/LDSSync.md)、[读分派](doc/Dispatch.md)、[请求队列与启动相位](doc/Ingress.md)|
|发射和时钟|[Mode 2 读与计算重叠](doc/ReadHandoff.md)、[标量写入窗口](doc/ScalarWindow.md)、[工作点与双时钟](doc/OperatingPoint.md)|
|维护与演进|[操作规则](AGENTS.md)、[待办](TODO.md)、[实施历史](doc/Implementation.md#实施记录)、[探针交付边界](../doc/architecture.md)|

## 离线使用

从仓库根进入 gfx1100。使用 Python 3.10+，基础分析只用标准库。以下示例不会启动 GPU。

```bash
cd gfx1100
out=$(mktemp -d)
python3 -B -m gpu_sim run gpu_sim/examples/residency.json
python3 -B -m gpu_sim run gpu_sim/examples/design.json
python3 -B -m gpu_sim run gpu_sim/examples/stream.json
python3 -B -m gpu_sim run gpu_sim/examples/core.json -o "$out/core.json" --html "$out/core.html"
python3 -B -m gpu_sim batch gpu_sim/examples/batch.json
python3 -B -m gpu_sim run gpu_sim/examples/identify.json
python3 -B -m gpu_sim run gpu_sim/examples/att.json
python3 -B -m gpu_sim run gpu_sim/examples/traffic.json
python3 -B -m gpu_sim requests
```

配置里的 file 相对输入 JSON 所在目录解析。有条件分支时通过 JSON 指定 entry、branches 和 steps。CLI 拒绝覆盖已有输出。加 `--detail` 保存事件，单独用 `--html` 时 JSON 保留汇总。网页内置数据，无外部网络请求。提交的网页只显示最后两轮，重新生成可查看全部。

### 调用接口

```python
from gpu_sim.api import analyze, batch
from gpu_sim.profile import load

p = load()
capacity = analyze(dict(kind="residency", waves=4, vgpr=248, lds=24576, grid=240), p)
bound = analyze(
    dict(
        kind="bound",
        nodes=[
            dict(id="A", cycles=80),
            dict(id="B", cycles=40),
            dict(id="C", cycles=60, after=["B"]),
        ],
    ),
    p,
)
load_lds = "ds_load_b32 v2, v0"
wait = "s_waitcnt lgkmcnt(0)"
add = "v_add_f32 v3, v4, v5"
loop = dict(assembly="\n".join((load_lds, wait, add)), lds=4096)
overlap = dict(loop, assembly="\n".join((load_lds, add, wait)))
result = analyze(loop, p, detail=True)
cache = {}
candidates = batch({"base": loop, "overlap": overlap}, p, cache=cache)
```

调用者需要确保比较的候选完成相同有效工作，按每步周期而非总耗时比较。缓存为调用者持有的字典。批量接口无法判断数值等价或工作量等价。只复制 gpu_sim 目录和紧凑 profile 到 CPU 主机即可运行自带汇编字符串的普通实验。真实文件示例、历史模型、回放、校准和整体验收需要保留对应的仓库输入。测试使用 pytest。

默认从首条指令进入，每轮一步。显式声明分支和每轮有效步数，通用入口不会根据标签或指令数猜测。批量比较先核对 steps、资源、缓存情景及工作量。取 `status`、`diagnostics`、`converged` 和 `advisory_rank` 联合判断，勿按模拟名次直接淘汰候选。诊断场景及适用边界见[设计文档](doc/DesignDoc.md#发射敏感性与诊断)。

## 增量模拟与排程边界

从 gfx1100 目录运行。以下两条路径继承同一条读请求，分支间互不影响。

```python
from gpu_sim import create_state

root = create_state(waves=4, cache="GL2", mixed_compute=True)
root.step("ds_load_b128 v[40:43], v80")
add = "v_add_f32 v60, v61, v62"
wait = "s_waitcnt lgkmcnt(0)"
print(root.query(wait))
for suffix in ((add, wait), (wait, add)):
    path = root.fork()
    for instruction in suffix:
        path.step(instruction)
    print(path.finish()["elapsed_sclk"])
    result = path.steady_state(iterations=12)
    print(result["first_sclk"], result["period"], result["converged"], result["warnings"])
```

- [state.py](state.py) 与 engine.simulate 使用同一事件循环。多波在同一静态序列上独立推进，事件堆首次需要未知指令时暂停。step 只提交已确定的事件。query 在临时分支上执行相同操作。详细模式返回该指令的首个发射事件，屏障最终释放时间需在 finish 的 events 查看。detail=False 省去事件列表，此时 step 和 query 返回前沿时钟。
- pc 为字节地址。step 接受字符串或已解码的 Inst，按排程更新 PC。taken 用于字符串形式的分支。addresses 为指令对应的 lane 字节地址。mixed_compute 表示完整序列是否含向量、矩阵或特殊函数计算。已知指令包应显式传入。未知时若先写后首次出现计算，模拟器会按完整执行规则重新建立一次前缀。
- snapshot 给出可复核的波状态、端口、计数器、写回、缓存和事件前沿。profile 作为只读数据共享。fork 用于构造后继，finish 在隔离副本中排完落后波。steady_state 保留端口、在途访问和寄存器依赖，重复整个已给序列。period 是相邻轮完成边界之差除以 steps 后的后半段中位数。converged 检查该段极差是否不超过中位数的 2%。它只说明有限窗口内稳定。
- lower_bound(remaining) 取已发工作完成时间、每 SIMD 的最小发射需求及矩阵服务需求的最大值。只针对相同配置的单轮 elapsed_sclk。若未知的计算标志会触发写前缀重算则回退到平凡下界。priority 只供探索。continuation_key 仅在无事件明细、无重叠统计、已知计算标志且各波均消费完整前缀时返回。复用还要求相同配置、相同已排指令集合、相同后续指令及地址。稳态要重读前缀，禁止合并。
- [联合回归](../asm_opt/doc/schedule-audit.json) 使用已公开的实测数据。模型精度和搜索质量分开报告。修改接口后重跑 validate，源码摘要变更会更新 matches_frozen。不得据此重新标注盲测或调整历史结果。

### Wave32 全开与全关谓词

对直接写入 `exec_lo` 的 `s_mov_b32` 和 `s_cselect_b32`，仅支持全零与全一立即数。跟踪 SCC、EXEC_LO 写回，以及后续向量计算和向量访存的隐式读取。显式计时路径不求值标量谓词。快慢模型均按路径中列出的指令保留完整 wave 的资源请求，详细模拟产生警告。该假设可能高估被屏蔽 wave 的请求数，不能用来证明寄存器覆盖安全、实际命中率或带宽。局部掩码和未建模的显式 EXEC 操作拒绝解码。

## 工作点敏感性

以下命令在 gfx1100 运行，只回放已保存的输入，不设置设备时钟。

```bash
python3 -B -m gpu_sim run gpu_sim/examples/operating_point.json --detail
python3 -B -m gpu_sim run gpu_sim/examples/clock_scan.json
python3 -B -m gpu_sim run gpu_sim/examples/clock_bridge.json
```

三个示例依次演示指定频率下的条件预测、按实测窗口扫描，以及同一二进制的交错双档审计。[输入与假设](doc/OperatingPoint.md#投影输入)说明参考档案、时间分量、共享带宽和外推限制。投影只用于诊断。

### 快速提案的波数限制

`fast.Model` 默认只接收每个 SIMD 至多一波的均匀发射。调度器可显式启用 `allow_shared_simd_proxy=True`，传入同一 TG 的实际波数（1～32，需有对应的屏障测量）。快速模型按该波数查屏障服务、折算共享 LDS 需求并检查矩阵布局标定范围。超过物理 SIMD 数时，它仍只回放一个代表波，不能预测同一 SIMD 上多波交错、调度公平性或相位差。只能用于生成候选。详细模型另按实际发射配置回放，真机晋升必须有独立测量。

### 显式地址依赖图与写请求

`gpu_sim.bounds.predict(ops, waves, profile)` 预测同构 wave32 的一张操作图。
每项含唯一 id、kind 和完成依赖 after。global_write、lds_read、lds_write
需要 width_B（4/8/16）与 32 个逐 lane 字节地址 addresses；另支持 valu、salu、barrier。
输入顺序用于同级调度。地址必须自然对齐，输入负责提供正确的别名和排空依赖。
输出 lower 是模型内资源和路径下界，estimate 为按端口与完成依赖排布的周期，
upper 是串行加冷写服务的压力情景。三者单位均为 SCLK。它们不构成物理保证或统计置信区间，
certified 为 false 时禁止据此永久淘汰候选。模型假设相同 wave 工作量，不覆盖不同 wave
间的全部冲突、缓存命中和时钟漂移。VS 完成仅代表应答，不等同于外部可见性。
原有逐指令模拟对 b64 与非连续地址按实际触达行数外推，保留作用域警告。

在 gfx1100 下用 `python3 -m gpu_sim.write_service hw_prob/gpu_sim_prob/calibration/write_stream.json /tmp/write_service.json`
重新辨识，和 profiles/write_service.json 比较。训练只用稳定组。单 wave 对齐突发的斜率和截距
估计每行间隔及含回边的排空成本，多 wave 长突发估计共享吞吐。混合差分仅用于探针重放；
依赖图单独按 DS 发射周期、bank 分布和完成依赖计算重叠，避免重复收取等待。
`python3 -m gpu_sim.audit.write_stream` 在独立留出上报告完整与稳定子集的绝对百分误差、
相差超过 5% 的排序对数和正确数。此结果不验证任意依赖图。

### CPU 预排序及独立留出

对已解析、合法、单一路径的候选，用同一个 `fast.Model` 编译指令并重排已编译
对象，调用 `fast.screen.estimate(code, steps=1)`。输入为非空元组或列表，
`steps` 为每圈有效步数。第一次回放建立跨轮状态，第二次的发射周期除以步数
作为预估成本。该接口不做稳态检查。长尾、近似并列、跨波争用和路径变化需
保留候选进入后续验证。实际搜索预算与剪枝由调用方管理。

```bash
cd gfx1100
python3 -B -m gpu_sim.audit.issue_report --costs
```

该命令离线校验[原始时钟归档](reports/issue-pairs-v1.json.xz)并计算
[独立探针](../hw_prob/gpu_sim_prob/README.md#混合发射和部分等待)的预测误差和排序。
`matches_current` 核对当前预测与冻结预测逐项相等。预估输入经过类型检查，
拒绝第二圈会耗尽的迭代器。模型参数未回填，历史材料只供回归。
使用 GL0 热读假设、连续地址、无 LDS bank 冲突和均匀波投影。没有直接观测命中率、
逐指令发射、队列归因和跨波仲裁。原始读请求与混排斜率不能解释为裸存储延迟。

|冻结分组|窗口|绝对周期 MAE|MAPE|显著配对正确|实测并列|父子方向正确|Top-2 留住最快|Top-2 误剪改善项|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|对照|36|25.33|18.27%|45/45|9|27/27|9/9|9/27|
|留出|72|25.83|16.89%|99/99|9|54/54|18/18|18/54|

同工作量下慢者超过快者 5% 计显著。所有窗口稳定，五圈基线均收敛。
分组内父项先算后读，子项全是正收益，不能代表任意变换的胜负分布。
留出单选平均损失 0.14%，最大 0.85%。假设只保留预测前两项（边界同分全留），
每个四项组会丢掉一个仍显著优于父项的子项，误剪率 33.33%。因此本组不支持
自动硬剪枝。留出按 LDS、全局读、两者混合分组 MAPE 分别为 13.6%、16.8%、
20.3%。按 1、2、4 波分组分别为 17.0%、16.7%、16.9%。训练与留出配置、
ISA 体和寄存器依赖指纹无重叠，执行单元族重叠 72/72。跨族泛化仍未知。

`--costs` 使用 108 条路径，每组重复 3 次取 5 组中位数，每次独立报告耗时。
一次本机 CPU 测试每条 ISA 解析 220.34 μs、已解析路径清空 LRU 后编译
85.75 μs、热 LRU 编译 12.25 μs。复用编译对象时两圈预估 37.44 μs，
五圈 `steady` 110.62 μs。两圈与五圈在这批样本上打分一致。计时不含
加载 profile、构造模型、合法性检查和搜索开销。不同 CPU 应重新运行。
