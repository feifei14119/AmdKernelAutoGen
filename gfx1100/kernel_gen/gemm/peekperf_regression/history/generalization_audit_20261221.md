# gfx1100 公共工具泛化审查 · 2026-12-21

> 历史审查。下文的“当前”限于被审版本。最新职责、源码入口、后续修复和验收见[调度架构](../../../../doc/architecture.md)。

审查版本 `390731b`。只读检查源码、重新生成探针描述、离线重放既有真机记录。没有新增硬件采集。覆盖三个公共模块及 GEMM 交接入口，未逐项验证所有已退役探针或其他算子的端到端效果。

## 结论

没有发现公共核心直接依赖 op、按 GEMM 名称、历史赢家 ID 或矩阵尺寸修正周期。存在可复现的候选标签偏置、实验模型参与排名和标定范围外推。当前数据不足以证明未见算子上的泛化。精度失败可能来自缺失机制、测量不稳定、覆盖不足或过拟合，不能仅据误差区分原因。

## P0 · 两个影响候选选择的反例

### 实验模式可以在相同 ISA 上胜出

[engine.py](../../../../gpu_sim/engine.py) 的 dispatch_experiment 只添加 diagnostic only 警告。[api.batch](../../../../gpu_sim/api.py) 单独过滤 split_sensitivity，遗漏其他实验分支。在 gfx1100 目录运行下列代码。

```python
from gpu_sim.api import batch
src = """ds_load_b128 v[40:43], v120
ds_load_b128 v[44:47], v120
ds_load_b128 v[48:51], v120
v_wmma_f32_16x16x16_f16 v[16:23], v[0:7], v[8:15], v[16:23]
s_waitcnt 0"""
r = batch({"base": dict(assembly=src),
           "test": dict(assembly=src, dispatch_experiment="tiered")})
print(r["tied_best"], [(x["period"], x["status"]) for x in r["retained"]])
```

默认 70，tiered 63 SCLK/step，两者均收敛且状态为 experimental。只有 test 进入 tied_best。这个差异完全来自模型切换。batch 自带 advisory_only，未发现当前 GEMM Online 用它直接决定最终成绩。建议让引擎统一返回诊断资格，保留所有观测，所有排名入口排除纯诊断结果，不允许跨模型场景竞争。对各实验开关和组合执行同源 ISA 对照。

### 相同候选改名改变搜索结果

[search.py](../../../../asm_opt/search.py) 的 search 在轮询前优先放置 matrix_spacing、redundant_vm_wait、advisor 三类桶。使用 [test_engine.py](../../../../asm_opt/test/test_engine.py) 的 SAMPLE，只有三条 v_mov_b32 和一条 v_add_nc_u32。

```python
from asm_opt.test.test_engine import SAMPLE, parse, Generic, dependencies, search, NullModel
p = parse(SAMPLE)
for label in ("other", "matrix_spacing", "advisor"):
    class Provider(Generic):
        def strategies(self, p, level):
            for name, order in [("first", [1,0,2,3]), (label, [0,1,3,2])]:
                yield name, [dict(op="schedule_region", region=list(range(4)), order=order)]
    g = Provider()
    r = search(p, dependencies(p), g.groups(p), g, NullModel(),
               dict(level="L2", budget=1, width=2, seed=42))
    print(label, r["archive"][r["selected"][0]]["order"])
```

other 选中 [1,0,2,3]，另两个名称均选中 [0,1,3,2]。建议用合法动作、依赖结构、资源和覆盖度分配预算，稳定平局键基于规范化动作，显示标签不应影响入选。另需检查 [micro/search.py](../../../../asm_opt/micro/search.py) 的串联生成器，前一类提案可能耗尽 proposal_limit。矩阵指令保序可能是安全证明的限制，不能为扩展空间直接删除。

当前 [GEMM Online](../../asm_opt_plugin/online_space.py) 主要调用 micro.positions、cuts、quotas 和 tiered，不能把上述旧入口的偏置直接归因到现有 GEMM 成绩。[tiered.score](../../../../asm_opt/micro/tiered.py) 的布尔量仅表示收敛。建议把收敛、模型适用性、能否据此剪枝分别传递，保留独立探索预算。

## P1 · 标定范围与留出集

[placement.py](../../../../gpu_sim/placement.py) 以 48 TG、每 TG 4 wave 的 Mode 2 FP16 WMMA 测量辨识寄存器相对位置。另有旋转源验证。使用位置本身有证据。[engine.py](../../../../gpu_sim/engine.py) 传入每 TG waves，忽略 groups。四波双 TG 仍然命中四波参数，八波单 TG 则回退。用下面的独立累加链在相同总驻留波数下检查适用范围。

```python
from gpu_sim.profile import load, WMMA
from gpu_sim.engine import simulate
from gpu_sim.isa import decode
p = load()
seq = [decode(f"{WMMA} v[{c}:{c+7}], v[4:11], v[17:24], v[{c}:{c+7}]", dep_mode=2)
       for c in (34, 42, 50, 58)]
for waves, groups in ((4,1), (4,2), (8,1)):
    print(waves, groups, [simulate(q, seq, waves=waves, groups=groups)["period"]
                          for q in (p, dict(p, placement={}))])
```

三组结果依次为 128/136、256/272、272/272。只证明参数启用范围有差异。多 TG 已有通用警告，实际硬件差异需独立采集。建议明确记录每 TG 波数、驻留 TG 数、分配和工作点，超出范围降级。不能强制不同 TG 组织具有相同性能。

[traffic.py](../../../../hw_prob/gpu_sim_prob/traffic.py) 的九个面板共 684 个描述，训练 268，留出 416。移除 split 字段后没有相同配置跨集合。按生成的循环体分组，70 个留出样本在训练组中有完全相同的 body，分布为 share 28、duplex 16、joint 16、roof 10。它们可检验启动参数迁移，但不能作为从未见过的指令结构。标签 train 只描述面板划分，不表示全部数据都参与拟合。

```python
from collections import Counter
from hw_prob.gpu_sim_prob.traffic import cases, body
panels = "levels depth share roof stores duplex joint transfer_mix confirm".split()
rows = [(p,c) for p in panels for c in cases(p)]
print(Counter(c["split"] for _,c in rows))
train = {tuple(body(c)) for _,c in rows if c["split"] == "train"}
print(Counter(p for p,c in rows if c["split"] == "holdout" and tuple(body(c)) in train))
```

建议按参数变化、未见依赖图、未见负载族、未见算子分别统计。冻结前对寄存器更名、等价地址及循环展开作规范化，保存分组清单和摘要。真实算子仅作为最终独立检查，不能参与公共标定。历史 GEMM 探针留在 regression。退役项目的快照字段名仍存在，不能据此推断运行时依赖。

## 离线验收

从仓库根运行，不复制 op。无需 GPU。

```bash
d=$(mktemp -d)
git archive 390731b:gfx1100 hw_prob gpu_sim asm_opt | tar -C "$d" -xf -
cd "$d"
PYTHONPATH=. python3 -B -m pytest -q --import-mode=importlib hw_prob/gpu_sim_prob gpu_sim/tests asm_opt/test
python3 -B - <<'PY'
from gpu_sim.validation import validate
from gpu_sim.profile import load
r = validate(load(), generic=True)
print(sum(r["gates"].values()), len(r["gates"]), r["coverage"])
PY
```

1,014 项测试及 31 项子测试通过。通用验收通过 6/55，分别为 residency、streams、conflicts、odd_cycles、repeat_lds、repeat_stream。这个比例统计门槛数量，不能换算成性能预测准确率。unseen、transfer、unrolled 分别有 81/144、76/144、69/144 在对应误差范围内。joint、transfer_mix 的显著配对排序分别正确 41/52、37/42。验证器明确给出 promotion=False、unseen_operators=unknown。历史报告与当前版本的门槛及结果可能不同。
