# 交付后短预热对照

在 GEMM 目录执行。两份 Online 批次已通过独立验收并保留各自的 `audit`。用设备探测所得的 HIP 序号、PCI 地址和两个批次编号设置下列变量。选择空闲的 gfx1100 设备，串行运行。AUTO 未锁频，可能改变排序。

```bash
export PYTHONPATH=.:../..:S1_design
python3 -B -m peekperf_regression.diagnostics.cross_core \
    "S5_isaOpt/out/online/$before" "S5_isaOpt/out/online/$after" \
    --device "$device" --pci "$pci" --out "$new_directory"
python3 -B -m peekperf_regression.diagnostics.protocol_audit "$new_directory" "$new_directory/audit.json"
```

- 采集器只执行短预热。每批测前等待至少 5 ms，按至少 128 次派发所需的最少完整输入环数预热。每个面板默认 32 个配对块，每块两份旧版、两份新版，每份 7 次派发。两个面板使用不同种子，保留逐波压缩 CSV 和 `samples.json`。
- 输出目录必须未占用。每份批次只取已交付的赢家。核对归档清单、测量行、源码、未插桩 CO、重建计时 CO 及核心字节区间。两批 MNK、wave 数、标称频率及输入轮换须一致。任一检查失败应排查证据，禁止改用近似窗口。
- 审计重新绑定两份归档，回放逐波计时，检查同版本 A/A、双时钟及工作点。换用其他归档根目录时向审计命令传入 `--online`。两个指标依次对应输入批次。不满足可比条件时保留报告并返回失败。
- 历史双协议数据只支持离线回放，审计要求原始两个协议的面板齐全、配对一致。审计不会运行 GPU 或自动补采。标称吞吐来自核心周期，实时时钟外窗包含读钟开销。此诊断不测整核，不用于训练、生成、晋升或替换正式赢家。

采集和回放均用 S5 的完整原始证据审核交付。启用写回优化时，`recommended.s` 对应经写回复验的最终交付，可能与冻结核心的源码不同。审核先核对写回选择及机器码前缀，再按冻结核心的计时记录绑定源码、原始 CO 和插桩 CO。交叉测量沿用冻结核心的窗口，不衡量写回性能。
