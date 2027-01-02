# gfx11-neo 加权图实验

## 2027-01-02 22:35 CST 冻结

在干净的 2852b4af04616ce21482f8111dae8444da1f55fe 导出 gfx1100，独立运行默认全预算 Peek。本机目录 /tmp/neo.LHOkZhCh，F.log 对应批次 1798900550396857037。启动前 card1 忙度 0，kfd 和 renderD128 无占用，03:00.0 AUTO。每批准备前等待 5 ms，按完整输入环向上取整到至少 128 次派发。自动调频可能影响排序。

复现时在空闲机器新建目录，恢复时只查原目录 online status 和进程，禁止重复 fresh。

```bash
d=$(mktemp -d /tmp/neo.XXXXXXXX)
git archive 2852b4a gfx1100 | tar -x -C "$d"
cd "$d/gfx1100/kernel_gen/gemm"
../../clock_control/clock.sh status
fuser /dev/kfd /dev/dri/renderD128
# 确认独占和 AUTO 后
python3 -B -u workflow.py online fresh --gpu >"$d/F.log" 2>&1
python3 -B workflow.py online verify
```

A 为同批原始 Flat，B 为当前周期预排布，F 为独立完整搜索。C 静态、D 增量、E 周期压力各从三份验证齐全的同批原始输入独立构造，每种每图一个候选。保持布局、任务划分和流水，变量限于 ISA 调度。禁止利用 F 排名选择设计、调权或回退。单列构造时间、提案和实测数、证明拒绝、预测、独立实测与外窗。以当前搜索最佳为门槛，另查历史回归。未决不计通过。

F 已启动，尚未确认任何性能。Peek 未通过，CSV 0/134，禁止提前运行。

## 首版单次构造

在 gfx1100 执行 `python3 -B -m pytest -q asm_opt/test/test_weighted.py`，30 项通过。独立审查及主管复核未见算子、形状、历史或图案分支。硬边由 Domain 和 Space 控制，性能边只影响优先级。C 使用最长后继路径，D 用 fast.preview 比较剩余工作、在途结果和就绪同伴，E 以单回边递归估计和折叠压力处理周期竞争。每路径冷启动，共享区只构造一次。压力使用初始时间窗并逐步消减，未解多回边联合约束。CPU 时间不含最终周期回放。单测不能替代完整 ISA、插件、二进制及真机验收，均待完成。

## Peek 离线验收

同批 validation_order 共 8 项，全部通过原始三份回执核验。A/C/D/E 合计 32 个程序，C、D、E 各 8 次单候选构造，各 8/8 通过 ISA 和插件证明、编译。每项均改变顺序，未覆盖可动区域数均为零。构造 CPU 合计依次 0.0780、0.1538、1.1868 秒，墙钟 0.0783、0.1543、1.1869 秒。证据 /tmp/neo-adapter-complete.uzEN49uO/results。复核了脚本的原始 CO 摘要、失败保留与双面板路径，相关 15 项测试通过。未确认新 CO 数值及性能，主循环外窗不代表整核。

在 gfx1100/kernel_gen/gemm 执行，真机须待 F 退出并核验独占后另用新目录加 --gpu。恢复同参数追加 --resume。

```bash
export PYTHONPATH=../..:.:S1_design
base=/tmp/neo.LHOkZhCh/gfx1100/kernel_gen/gemm/S5_isaOpt/out/online/1798900550396857037/baseline
python3 -B -m pytest -q S5_isaOpt/test/test_weighted_panel.py S5_isaOpt/test/test_online.py
python3 -B -m S5_isaOpt.weighted "$base" "$(mktemp -d)/results"
```

## B 与公共检查

同批 search/round-00000.json 至 round-00007.json 按 validation_order 各有 6 条 screen 和 confirm，合计 48。按顺序各设计预排布回执 Core SCLK 为 8797、8771.5、9446.25、10431、21788.75、21773.75、22133.25、22032.75。B 最高 106.815 标称 TFLOPS，只作第零轮观察。stats.seconds 合计约 22.0 秒，stage_seconds 合计约 40.8 秒，均非纯构造 CPU。F 尚在搜索。

在 gfx1100 以 ff0f543 执行 `./test/check_generalization.sh /tmp/neo.LHOkZhCh/generic` 成功。generic.json 仅 6/56 通过，分别为 conflicts、odd_cycles、repeat_lds、repeat_stream、residency、streams，其余 50 项含排名均失败。issue-ranking.json 留出 estimate 72 条，父项方向正确 54，保留冠军 18/18，漏掉改善 18/54，预编译 estimate 37.84 微秒，steady 105.35 微秒。不能据此硬剪或宣称预测达标。

## 23:12 首轮真机未通过

冻结副本 online verify 成功。F 按原预算收敛，共测试 1608（含 B 48），搜索阶段 1624.74 秒，含预排布和确认累计 1754.04 秒。最高 118.688070 TFLOPS，7894 Core SCLK，外窗 7160 ns。原分支 13a12b1 按上节命令以 "$base" /tmp/neo.LHOkZhCh/acde --gpu 运行。A/C/D/E 全部通过数值和双面板工作点检查。以下按队列列出标称 TFLOPS，B 为预排布复测，其余为独立确认。各列最高可能属于不同工作量，禁止直接比较不同设计的周期。

|队列|A|B|C|D|E|F|
|---|---:|---:|---:|---:|---:|---:|
| 1 | 68.998|106.505|67.187|70.909|71.385|118.688 |
| 2 | 69.309|106.815|67.448|71.125|71.543|118.343 |
| 3 | 66.785|99.185|65.925|69.095|69.479|114.245 |
| 4 | 65.295|89.821|64.731|68.194|67.439|94.859 |
| 5 | 76.806|86.001|75.191|79.022|79.254|99.038 |
| 6 | 76.649|86.060|75.011|78.861|78.974|94.158 |
| 7 | 73.655|84.662|71.049|77.170|77.960|97.094 |
| 8 | 73.461|85.048|70.914|76.948|77.759|98.543 |

E 最佳 79.254（66.78%），预测 26401.175，实测 23643.5，外窗 20200 ns。A/C/D 各自最高对应实测 24397、24921、23713，外窗 20800、21240、20240 ns。未独立测新方案整核。固定等待之间的重排在全部设计落后，下一步扩大可证明的调度范围。CSV 0/134。
