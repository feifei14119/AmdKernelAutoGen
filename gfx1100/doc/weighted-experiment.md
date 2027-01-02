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
