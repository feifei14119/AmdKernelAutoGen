# gfx1100 指令搜索空间与剪枝

[ScheduleContract 和 ProgramState](../contract.py) 定义准入对象及物理版本复核。在线变换经[组合注册](../micro/composite.py)和[重放](../micro/online_replay.py)约束，见[生成与选择](../micro/online_space.py)、[策略配置](../online_policy.py)和[双组确认](../confirmation.py)。

## 从单轮位置到多轮路径

[通用架构](../../doc/architecture.md) 要求同时检查变换的可表达性、可达性和固定预算内实际覆盖。单一排列不能表示等待增删或寄存器改写。保留每个父程序的实际指令、原始身份映射、数据路径、证明与变换记录，动作后按新状态重新验证。命名只用于分发、重放和报告，不得依据名称推断性能。

[在线调度](../online.py) 中 schedule 根据各设计的本批配对收益、试验数与剩余预算分配工作，optimize 组织迭代及检查点。evaluate 在编译、校验、二进制去重后安排筛选与复测。Evaluator 提供 build、validate、measure、rate、admissible 回调。不同问题必须提供可比较的归一化速率。不得将同一派发内的 wave 计作独立样本。

## 接口与分工

- [space.py](../space.py) 处理一组静态 ID 上的前驱掩码、就绪集、传递约简、操作组和计数。它不读取 GPU 型号、算子或模型评分。
- [schedule](Schedule.md) 面向已验证直线片段。传入 instructions、dependencies、chains 和 operation_groups。原有的保守访存和矩阵顺序仍然有效。它适合用小规模穷举核对优化器。
- [Domain](../micro/domain.py) 面向 flat 程序，利用 CFG、allowed、scopes、操作组和硬件安全证明生成各区域。scopes 是完整、互不重叠的连续静态 ID 列表，每个列表最多覆盖一个迭代步。插件另给动态 loops、额外依赖及完整语义检查。没有可靠边界就不扩大作用域。
- [scoped.shortlist](../micro/scoped.py) 使用已知路径、gpu_sim.fast.Model 和详细模拟 evaluate 回调，返回暂定顺序和统计。没有模型可用 unscored。提议必须经过 edit、certify、插件回放和源码一致性核查。Advisor 接口保留，默认不调用。性能排序不提供正确性证据。
- gpu_sim 只评价给定顺序的执行行为。算子插件不用复制排程器，不根据历史最快源码或实测标签生成候选。[公共引擎](../online.py) 调用执行适配完成测量，按本批反馈决定下一轮。算子入口负责目标、总预算、独立验收和交付。

## 两类约束

每条指令以父程序中的稳定整数 ID 标识。组描述使用同一坐标系，ID 必须严格递增。例子中的三次请求仍然允许与外部计算穿插。

```json
{
  "operation_groups": [
    {"id":"input","instructions":[0,1,2],"ordering":"ordered","strength":"soft"}
  ]
}
```

| ordering | 规则 |
|---|---|
| free | 不增加本组顺序，不取消已存在的边 |
| ordered | 按 ID 链保序，默认允许外部指令穿插 |
| atomic | 连续 ID 整组移动，开始前先等齐全部外部前驱，开始后强制走完 |
| pinned | 锁定原位，其他指令也不能跨过该位置 |
| equivalent | 只在指令身份和上下游依赖相同、无访存且无原子冲突时消除对称排列，不能证明就拒绝声明 |

strength 默认为 hard。只有 ordered 支持 soft。allow_interleave=false 等同于 atomic。组的名字只作标识，不参与优先级计算。没有组描述的连续同资源段可推断软保序。硬约束无论压力多大都不能自动放宽。软保序是搜索偏好，不保证组内调换没有性能影响。

对于 A → B 和独立 C，增量就绪集起初只有 A、C。发射 C 后必须选 A，最后为 B。合法全集为 ABC、ACB、CAB。五条完全独立的指令中三条保序时由 120 缩至 20。真实 global_load 还受 VM 计数约束。具备完整 vmcnt(0) 证明的三个互不重叠读可在放宽后由 1 增至 6；部分等待、提前使用、发布、缺失排空均保持原顺序。

## 精确层与证明

1. 从寄存器 RAW、WAR、WAW、隐式状态、访存、异步请求和语义边建立前驱掩码。回边保留在 CFG 和稳态回放中，不把跨轮边当作本轮拓扑边。只对零距离顺序做传递约简，原图留作复核。
2. 仅扩展就绪节点，发射后只检查受影响后继。唯一就绪没有分叉。仅当两个同流独立读在所有后继路径均能证明完整排空，且等待前目的寄存器无使用或覆盖，才考虑放开请求顺序。DS 使用 LGKM，global 使用 VM。跨 barrier 只允许可证明独立的寄存器操作。普通 GLOBAL 读可跨单独 LGKM 等待，普通 DS 请求可跨单独 VM 等待，必须通过[在途冲突检查](../micro/sync.py)和[分流次序证明](../micro/streams.py)。同步点不互换，禁止移动越过循环、分支、迭代步和尾部。
3. Space.count 通过有界动态规划计数。exact=false 时 value 为计数截断值或 null，后者代表状态预算耗尽。strict 和 hard 分别统计保留软链与完全放松后的图路径。hard_edges 为原硬约束数，reduced_edges 为当前视图约简后的边数，口径不同。计数不包含最终语义证明。
4. Domain.enumerate(limit, validate, strict=...) 对小域按不同区域独立取笛卡尔积。记录 leaves、forced、rejected、complete 和保留顺序。只有 complete=true 才覆盖该视图。shortlist 在确定性预算下对总节点少于 400 且路径数同时不超过 steady 和 detail 的小域自动启用，不做结构压缩。外层仍须复核算子语义，导出预算可以小于枚举数。
5. 直线片段的 exact + elapsed 才用可证下界做分支定界。相同已发射集合、完整 continuation_key 和下一条 ID 可共享状态转移。保留不同顺序和并列解。steady_throughput 不复用单轮下界或单轮等价关系。耗时相同本身不能证明状态等价。

## 大空间搜索

- 第一层按祖先闭包生成反序邻域。对没有依赖路径的 i < j，将 j 和尚未执行的前驱按原序提前到 i 前，其他指令保持相对顺序。同构区域可共用动作，非同构区域单独产生。它覆盖成对改变，不能代表所有联合排列。
- 同时执行全域随机拓扑采样、关键路径、就绪束搜索、局部窗口枚举、多起点、插入、旋转、退火和组合。局部精确不意味着联合穷举。额外的中点穿插与同步对照通过 structural_hints 关闭。关闭后 DAG 本身仍可合法穿越同步点。
- relaxation=strict 对所有阶段强制软链。adaptive 同时保留保序、瓶颈组放宽和全局自由探索。两轮快速模拟累积停顿，沿 RAW 回传到生产者，按组汇总选目标。free 忽略软链，仍须通过硬约束。free_reads 和 free_matrix 可进一步限制同类换序。
- 完整置换做精确去重。指令资源序列、位移和段长度分桶仅用于启发式保留。快评、跨轮复评和详细模型预算独立，默认 10000、256、48。详细阶段轮转覆盖不同资源对，最多预留四分之一给领先反序周围的相邻合法排列。local_detail 记录局部名额，local_extra_scores 记录其额外快速和稳态计算。polish 是可选的有序前缀扩展，要求启用结构提示且不能用时间截断。所有候选包含父程序 ID 对应的动作。
- 查看 constraints、targeted、families、windows、fast、steady、refinement 和 stop。若统计出现 blocked、duplicate、stagnant，应结合对应计数和停止原因判断。只有可证明的约束能缩小合法全集。预算耗尽、近似分桶、停滞停止或没有找到更快方案都不能宣称全局最优。

## 验收

从 gfx1100 执行 `python3 -B -m pytest -q asm_opt/test/test_space.py` 和 `python3 -B -m asm_opt.test.schedule_audit --out "$work/audit.json"`。使用独立穷举核验小域、原子块、错误等价声明、跨同步、部分等待、无矩阵、不同宽度和 BF16。分别报告模型排序质量和搜索覆盖。已用于开发的数据只能作回归。更换算子后要以独立输入和真机留出数据重新验收。

## 逐指令编辑

实例以一个冻结的 Domain 为边界。数字、字符串 "#5" 和 "opcode#ordinal" 按原始程序零基寻址，移动后 ID 保持不变。位置按当前父版本的绝对顺序计算。以下示例假定指令存在且可交换。

```python
from asm_opt.micro.editor import ScheduleEditor

editor = ScheduleEditor(domain, check=check_order)
choices = editor.positions("#5")
trial = editor.fork()
trial.apply([{"op": "move_after", "source": "#5", "target": "#1"}])
trial.undo()
trial.apply([{"op": "layout", "anchors": [1, 2, 3], "slots": {"0": [5, 6], "1": [7]}}])
```

move_before、move_after、swap 使用 source 和 target。insert 使用 source 和最终零基 position，move_block 使用连续 ID 列表（在父序中相邻）与 position。layout 要求 anchors 按现序出现，slots 的键是锚点序号，值按给定顺序紧接该锚点，填充指令不能重复或兼作锚点。propose_layouts 可在多个分支试排。apply 将动作列表作为一个事务，只允许发射通过验证的最终序列。失败时保留原状态。

destinations 用硬依赖和原子链接求单移域，允许不连续位置。positions 返回逐位置诊断，legal_positions 只保留通过编辑器验证的位置。strict 可增加域约束。编辑只重查受影响的区域，再运行独立 certify 和可选的 check_order(list_of_ids)。回调需确定性，拒绝时抛 ValueError 或返回 False，分支共享最近 256 项成功验证缓存。未提供回调时不代表客户端语义已证明。未知语义保持原有保守边界，不允许跨控制流、循环或尾部排程。

自动提案轮转多个父版本，按已尝试次数、上次编辑边界、资源差异和位移排列单移，交替取相邻、2–4 位和更远位置。间隙布局双向尝试相邻资源流及等分位置流。另有交换、两个不相交的短移、3/4 条小窗口排列。按最终序列去重，记录动作以便重放。总尝试预算可能在任意方向耗尽，完整单移域不等于全序列穷举。搜索不依赖外部建议服务。
