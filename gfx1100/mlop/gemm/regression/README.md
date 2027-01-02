# MLOP 日常性能回归

默认用 [cases.txt](cases.txt) 的 7 个完整问题 ID，从 134 题中覆盖 M、N、K 各自的最大值与最小值。保留三种输入精度、两种布局、非紧凑步长和预填充、解码路径。按[首版性能表](../llm_study/performance.csv)中自研整核 TFLOPS 选取峰值题，固定清单以便跨版本比较。表中编号按原清单从 1 起算，运行目录按下表依次为 case-001 到 case-007。

| 原编号 | M × N × K | 输入 → 输出 | 布局 | 用途 |
|---:|---|---|---|---|
| 11 | 128 × 128 × 64 | FP16 → FP16 | RCR | QK，短 K，lda=896 |
| 16 | 128 × 64 × 128 | BF16 → FP32 | RRR | PV，窄 N，稠密转排 |
| 27 | 128 × 151936 × 896 | FP16 → FP16 | RCR | 预填充 LM Head，最大 M 和 N |
| 40 | 1 × 151936 × 896 | BF16 → FP32 | RCR | 解码 LM Head，最小 M 和最大 N |
| 50 | 32 × 1 × 1 | FP32 → FP32 | RRR | RoPE 外积，最小 N 和 K |
| 94 | 128 × 2048 × 8192 | FP16 → FP32 | RCR | Down Projection，最长 K 归约 |
| 103 | 128 × 16384 × 2048 | BF16 → BF16 | RCR | Gate/Up 投影，归档最高 71.785 整核 TFLOPS |

## 使用

在已提交且干净的仓库根目录执行。每次新建独立证据目录。第一条命令只列出预算，不占 GPU。

```bash
suite=gfx1100/mlop/gemm/regression
python3 -B -m harness.adapters.mlop "$suite/../llm_study"
export HARNESS_HOME=$(mktemp -d)
echo "$HARNESS_HOME"
python3 -B -m harness create "$suite/task.json"
python3 -B -m harness run mlop-regression mlop --gpu
python3 -B -m harness check mlop-regression
```

AUTO 可能影响排序。沿用批前等待 5 ms、至少 128 次整环预热、8 轮初筛、24 轮确认和 24 轮独立外部对照。外部耗时比上限仍为 1.10。比较版本时按 [Harness 交叉验证说明](../../../../docs/harness/README.md)运行 mlop_cross，A/A、A/B、B/A 共 21 个面板。外部门槛通过不能证明与旧版等效。

本任务只验证 7 题，不代表其余 127 题。明确要求全量研究时使用 [AGENTS.md 第 6 节](../AGENTS.md)。不改变 Peek Perf、CPU 测试或模型端到端验证。修改清单需遵循原题顺序，同步更新覆盖测试，并新建任务。
