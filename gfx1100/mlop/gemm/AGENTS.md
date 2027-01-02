# 在 gfx1100 上复现 LLM 的固定 GEMM 搜索

本目录管理模型问题、整核对照和逐题交付。生成器在 [kernel_gen/gemm](../../kernel_gen/gemm/AGENTS.md)。先读 [gfx1100 测量规则](../../AGENTS.md)、[模型来源和布局](llm_study/README.md)、[已知故障](../../doc/known_issues.md)。以下命令使用同一个 Bash 会话，路径按当前仓库结构给出。旧 JSON 内的 `gfx1100/op`、`llm_study/results` 和 `/tmp` 是历史记录，不要按原绝对路径执行或批量改写历史。

## 日常性能回归

默认只跑 [regression/cases.txt](regression/cases.txt) 中的 7 题，按[回归说明](regression/README.md)使用 Harness 的 mlop 门和同一清单交叉复测。不得把子集通过写成 134 题全部通过。仅当用户明确要求完整研究或全量复现时执行第 6 节全表流程。单题排障、归档一致性检查和既有测量要求不变。

## 先选择复现目标

| 目标 | 执行章节 | 成功依据 |
|---|---|---|
| 核对已有 134 项结果，不占 GPU | 1、2、9 | 清单、证据、源码和哈希一致 |
| 运行一个已交付 kernel | 1、3 | 汇编链接成功，Host 全量校验通过 |
| 从问题定义重新搜索，不发布 | 1、2、4、5 | 独立生成候选，8 轮初筛、24 轮确认、24 轮外部对照 |
| 逐题优化并发布 | 1 至 9 | 每题独立通过正确性、外部对比、回归和交付审计 |

**固定问题以完整 kernel 耗时为目标。** 默认 Peek Perf 单独验收生成器。不要让 Peek 自动选的 MNK 取代模型给定的规格，也不要用主循环标称吞吐参加外部排名。当前固定流程以 S1/S2/S3 的 dense、decode 扩展和整核实测搜索为准。早期标准流程见 [fixed.md](llm_study/fixed.md)，其适用范围和预算不同。

## 1. 环境和工作目录

在仓库内执行。先记录本次提交、工作区变更、子模块、GPU、驱动和 ROCm 版本。物理机参考为 RX 7900 XTX、gfx1100、wave32、ROCm 7.2。离线清单无需下载权重。编译需要 HIP、LLVM、hipBLAS 和 rocWMMA 头文件。

```bash
set -euo pipefail
repo=$(git rev-parse --show-toplevel)
gen="$repo/gfx1100/kernel_gen/gemm"
ml="$repo/gfx1100/mlop/gemm"
study="$ml/llm_study"
export ROCM_PATH="${ROCM_PATH:-/opt/rocm}"
export PATH="$ROCM_PATH/llvm/bin:$ROCM_PATH/bin:$PATH"
export PYTHONPATH="$gen:$gen/S1_design:$repo/gfx1100"
work=$(mktemp -d /tmp/gfx1100-llm.XXXXXXXX)
echo "$work"
cd "$repo"
git status --short --branch
git rev-parse HEAD
git submodule status -- gfx1100/kernel_gen/gemm/S6_bench
cd "$gen"
```

若子模块未初始化，在干净的复现副本执行 `git -C "$repo" submodule update --init --recursive -- gfx1100/kernel_gen/gemm/S6_bench`。保留仓库锁定的版本。不要覆盖有本地修改的子模块。以下为编译与真机测试前的检查。只有实际比较 GGML 时才需要构建 llama.cpp。

```bash
cache="$gen/S6_bench/out/llama-hip/CMakeCache.txt"
if [[ -f "$cache" ]]; then
    grep -Fx "CMAKE_HOME_DIRECTORY:INTERNAL=$gen/S6_bench/llama.cpp" "$cache"
    grep -Fx "CMAKE_CACHEFILE_DIR:INTERNAL=$gen/S6_bench/out/llama-hip" "$cache"
fi
rocminfo > "$work/rocminfo.txt"
grep -m 1 -w gfx1100 "$work/rocminfo.txt"
hipcc --version
python3 -B -m pytest -q S3_asm/test/test_dense.py S3_asm/test/test_decode.py \
  S6_bench/external/test_fixed.py "$study/test_search.py" "$study/test_archive_previous.py" "$study/test_context_confirm.py"
bash S6_bench/external/build_ggml.sh
python3 -B -m S6_bench.external.fixed --build-only
python3 -B -m S6_bench.external.fixed --build-only --llama
```

若上述任一缓存检查失败，或 CMake 提示源目录、构建目录不匹配，保留旧目录与错误日志。不要改写缓存路径、复制旧动态库或只给 build_ggml.sh 换输出目录。fixed.py 固定读取 S6_bench/out/llama-hip/bin，并在 S6_bench/out/fixed-build 缓存带路径的 Host。另开 Bash，在原仓库运行下列命令隔离已提交快照。若需验证未提交修复，单独导出、审查并在副本应用补丁，记录补丁摘要。

```bash
set -euo pipefail
src=$(git rev-parse --show-toplevel)
snapshot=$(mktemp -d /tmp/gfx1100-llm-src.XXXXXXXX)
git clone --no-hardlinks "$src" "$snapshot/repo"
cd "$snapshot/repo"
git submodule update --init --recursive -- gfx1100/kernel_gen/gemm/S6_bench
```

在副本根目录从本节第一个代码块重新设置变量并重做检查。确认两处缓存均为本副本新建，完成 GGML HIP 库及有、无 GGML 两种 fixed Host 的编译后才能测量。不要与其他执行者并发跑真机。

正式测量前提醒用户 AUTO 调频会影响排序。默认设备必须是目标卡，电源策略为 AUTO。一次只允许一个代理在该卡上测量，包括 Peek、探针与外部对照。不要删除 GPU 锁绕过互斥。每次生成使用新的空目录，保存工作目录直到交付核验完成。

## 2. 从模型推导、核对并选择问题

1. 从上游模型配置、权重元数据和有版本号的推理代码核对隐藏宽 H、中间宽 F、Q/KV 头数、头宽 D、词表 V、共享权重、实际 dtype 和 tensor stride。记录来源和版本。现有快照为 Qwen2.5-0.5B 与 Llama-3.2-1B，单卡、batch 1、稠密非量化前向。没有加载整模型，也不报告端到端 token/s。
2. 分别枚举从空 KV 开始的 prefill 128，以及已有 127 个 token、加入当前 token 后可见长度 128 的 decode。二者是独立场景。按单头计 QK/PV，保留 batch_count 和 calls。融合 QKV、gate/up 和仅末 token 的 logits 是可选替代项，不与被替代节点相加。
3. 按 `A[M,K] × B[K,N] → C[M,N]` 核对。令 T 为当前 token 数、S 为可见 KV 长度、U 为 KV 头数乘 D。Q/O 为 (T,H,H)，K/V 为 (T,U,H)，gate/up 为 (T,F,H)，down 为 (T,H,F)，词表为 (T,V,H)。QK 为 (T,S,D)，PV 为 (T,D,S)，RoPE 频率外积为 (D/2,T,1)。偏置、softmax、RMSNorm 和旋转操作不计入普通 GEMM。
4. `rcr` 表示 A、C 行主序，B 列主序。逻辑 B 常由 W[N,K] 转置得到。`rrr` 为三者行主序。LD 以元素计。预填充 QK 的单头 Q 视图行距可能为 H，不能直接取 D。若要打包，另测转换开销。归档名按连续下标命名，rcr 对应 CRC，rrr 对应 CCC。
5. 用 MNK、输入 dtype、布局、lda/ldb/ldc、累加类型和输出类型去重。合并模型与算子来源。BF16、FP16 分别比较同精度输出和 FP32 输出，累加要求为 FP32。RoPE 外积另用 FP32。不要将 FP32 输出的对照当成原生低精度前向。

```bash
python3 -B "$study/inventory.py" --prefill 128 --decode-kv 128 --out "$work/inventory"
cmp "$work/inventory/inventory.csv" "$study/inventory.csv"
cmp "$work/inventory/problems.csv" "$study/problems.csv"
id=bf16_rcr_128x896x896_ld896x896x896_bf16
python3 -B "$study/serial.py" --problem "$id"
```

原始清单为 204 行算子映射、134 个问题。新增模型先在临时目录验证参数量、图中次数、步长和去重，再更新 [inventory.py](llm_study/inventory.py) 及两张输入表。串行器读取本目录的正式清单，不会自动发现临时 CSV。切换上下文长度时先隔离输出，不能覆盖旧问题。

## 3. 只复跑归档，或独立复测原获胜汇编

从 [kernels.csv](kernels.csv) 依 problem_id 查目录。每个 [out](out/) 子目录的 `run.sh` 使用本目录 Host 和展开汇编，在临时目录组装、链接、执行并验证两槽输出。目录名不能唯一表达 LD 的问题另有 LD 后缀。

```bash
dir="$ml/out/gemm_bf16bf16_128Mx896Nx896K_CRC"
bash "$dir/run.sh"
```

这条命令只用于正确性，单轮输出不能作为正式成绩。若只想按原 CO 做 24 轮对照，下面的命令对应上述 BF16 样例。在其他问题上从同编号 `serial-search-*.json` 的 winner 取 kernel、grid、threads，从 problems.csv 取完整规格。符号包含保护后缀，调度名与符号可能不同。

```bash
symbol=dense_2x1_w1x1_p2_direct__b128_guard_v1
clang -target amdgcn-amd-amdhsa -mcpu=gfx1100 -c "$dir/$symbol.s" -o "$work/archive.o"
ld.lld -shared "$work/archive.o" -o "$work/archive.co"
sha256sum "$work/archive.co"
```

先与 kernels.csv 的 co_sha256 比较。若不符，记录工具链和反汇编差异，不得声称复现了原二进制。核对成功后才运行下列命令。

```bash
python3 -B -m S6_bench.external.fixed --mnk 128 896 896 --dtype bf16 --output bf16 \
  --layout rcr --ld 896 896 896 --candidate ours "$work/archive.co" "$symbol" 224 32 \
  --rounds 24 --llama --out "$work/archive-panel"
```

### 离线重建历史对照

若历史审计表的 source_commit 在当前导入仓库中不存在，记录缺失对象，区分“当前快照冷启动复现”和“旧版汇编重编 CO”。两者都不能证明原提交上的生成过程。第 9 节检查通过后，使用新目录重编历史胜者。工具不调用 GPU，也不发布，输出不得作为新生成或搜索输入。

```bash
python3 -B - "$study/final-audit.csv" <<'PY'
import csv, subprocess, sys
with open(sys.argv[1]) as f:
    refs = {r["source_commit"] for r in csv.DictReader(f)}
for ref in sorted(refs):
    if subprocess.run(["git","cat-file","-e",ref+"^{commit}"], stderr=subprocess.DEVNULL).returncode:
        print("missing source_commit", ref)
PY
controls="$work/previous"
python3 -B "$study/archive_previous.py" --out "$controls" > "$work/controls.log"
```

只需单题时给命令加 `--problem "$id"`。核验同编号设计、确认与独立面板的获胜记录，再从归档 Flat ASM 汇编链接并对照 CO 哈希。每题成功才在 `$controls/$id` 写出 rematch 需要的 summary.json，内容为原 serial-search 的 winner。任一校验失败即停止，保留证据，禁止补造摘要或将失败 CO 用于真机。

## 4. 从零生成固定问题，不触发 Git 发布

这是在 master 或其它普通工作分支上复现搜索的推荐入口。执行第 1、2 节后，以下命令在临时目录生成候选，并用现有程序完成筛选。**不得从 out、历史回归记录或旧获胜排程初始化新搜索。** 清单和搜索预算可作输入，历史成绩只能用于事后对照。

```bash
casework="$work/$id"
mkdir "$casework"
python3 -B "$study/serial.py" --cpu-only --problem "$id" --count 4 --work "$casework"
jobs=("$casework/$id"-*)
test "${#jobs[@]}" -eq 1
job="${jobs[0]}"
test -s "$job/compiled/candidates.json"
python3 -B "$study/search.py" "$job/compiled" "$job/search"
python3 -B "$study/rematch.py" "$job/search" --rounds 24 --llama --out "$job/external"
```

上面的 `--llama` 只对满足第 5 节条件的问题启用。若只生成不测量，停在 candidates.json。手动拆分调用不会自动执行 serial.py 的发布、报告和超限停止逻辑，必须核对第 5 节的比值。每次试验换新的 casework。若想直接调用生成器，下列命令等价于样例的编译阶段，输出另存。

```bash
python3 -B -m S3_asm.dense --mnk 128 896 896 --dtype bf16 --output bf16 \
  --layout rcr --ld 896 896 896 --count 4 --out "$work/dense-example"
python3 -B -m S3_asm.decode --mnk 1 8192 2048 --dtype bf16 --output bf16 \
  --layout rcr --ld 2048 2048 8192 --count 12 --out "$work/decode-example"
```

可选扩展需在新批次提前声明。S3_asm/dense.py 的 `--odd-strides B` 接受非负整数，默认 0。保留 `--count` 原前缀，按 i 从 1 到 B，每轮为所有双缓存线 K 旋转基准追加 (2i+1) 倍步长，沿用相同调度集合，去重且步长达到 K 时停止。奇数倍保持二次幂 K 的起点集合和周期。

### 每一阶段必须核对的内容

| 阶段 | 实际入口与输出 | 检查重点 |
|---|---|---|
| 固定语义 | [serial.py](llm_study/serial.py) 的 workload、family | 逐字段比对输入。M 小于 16 或 dtype 为 FP32 时路由 decode，其余走 dense。路由不等于支持所有输入 |
| S1 Design | [dense.py](../../kernel_gen/gemm/S1_design/dense.py)、[decode.py](../../kernel_gen/gemm/S1_design/decode.py) | 计划必须合法，检查网格、wave 分组、驻留、K 步长、缓冲、LDS 和地址范围。保留多种几何与线性对照 |
| S2 HIP | [HIP 生成器](../../kernel_gen/gemm/S2_hip/) | 每个设计有 HIP 实现。保留编译结果和源码哈希。HIP 是候选验证的一部分，独立标量参考负责裁判 |
| S3 ASM | [dense.py](../../kernel_gen/gemm/S3_asm/dense.py)、[decode.py](../../kernel_gen/gemm/S3_asm/decode.py) | 每个调度生成结构化与 Flat 两份汇编。两份 CO 必须逐字节一致。检查宏展开、链接入口、资源和地址保护 |
| 排程与搜索 | [search.py](llm_study/search.py) | 本路径在生成阶段枚举不同预取、发布和消费顺序，再实测排序。没有逐题运行默认 Peek 的 S4/S5 在线搜索器。记录实际候选和淘汰原因 |
| S6 对照 | [rematch.py](llm_study/rematch.py)、[计时器协议](../../kernel_gen/gemm/S6_bench/external/README.md) | 另开新面板，只带确认赢家与实际可用外部实现。核对 CO 身份、设备、误差和逐轮耗时 |
| S7 交付 | [table.py](llm_study/table.py)、[report.py](llm_study/report.py) 和第 9 节 | 交付源码、脚本、面板、版本和索引能互相追溯 |

Dense 要求完整 16×16×16 片段和 B128 对齐的行距。Decode 的 16 位输入要求 K、lda、ldb 为 8 的倍数，N 和 ldc 按输出向量宽对齐，RRR 还有额外约束。FP32 仅支持受限的 RRR、K=1 外积。若校验失败，报告不支持的原规格，不能悄悄更改 LD、精度、布局或向上补齐后声称同题。

### 汇编底线

- 当前固定问题用 Mode 0 硬件依赖跟踪，保留软件 DEPCTR、RAW/WAR/WAW 和回边证明。HIP 使用编译器模式。默认 Peek 仍用 Mode 2。见 [模式诊断](llm_study/fixed_mode_diagnostic.json)，驱动根因尚未证实。
- 所有矩阵向量全局读写、LDS 读写使用 B128。固定路径用硬件限界 `buffer_load_b128`、`buffer_store_b128` 和独立 SRD。只在物理单元素 FP32 输入使用有界标量读取。禁止 ds_permute、ds_bpermute。当前串行器也拒绝 v_permlane、v_swap。lane 内 v_perm 的成本应单列。
- 保护 ABI 保留 A、B、C、M、N、K、lda、ldb、ldc，偏移 48 另传每槽独立 16 字节错误区的指针。使用 [固定 Host](../../kernel_gen/gemm/S6_bench/external/fixed.cpp)，不要套用旧的九参数启动器。检查符号、描述符、TRAPSTS 和 sticky 标记。
- Design 阶段就安排预取、累加器清零、稳态、排空和 epilogue 软件流水。考虑转置计算和交替 tileN。C 转存使用独立生命周期，A/B 全部旧读完成后可复用 LDS，按实际同时存活峰值和硬件上限验证。覆盖尚未完成的 DS 读或省略同步均不可接受。存在 wave 提前退出时，不引入可能永久等待的跨 wave 屏障。

## 5. 测量、判定与故障处理

1. 初筛包含全部有效 HIP 和 ASM 候选，每个 8 轮。只按汇编中位数选前 4 个，逆序独立确认 24 轮。确认赢家交付为 `search/recommended.s`、`recommended.co`、`summary.json`。确认、外部面板与赢家的哈希必须一致。
2. 另测 24 轮。每题包含 hipBLAS，16 位输入加入 rocWMMA 对照，RCR 且 ldc=N 的非 FP32 输入再加入实际 llama.cpp GGML HIP。记录必要的转换和 cast。缺失实现留空，不能用 hipBLAS 替代 llama.cpp。参考覆盖数为 134、132、124。
3. 使用 S6 的同地址、多槽轮换、短预热和 HIP Graph 协议。每批准备输入前等待 5 ms，按完整环向上取整至至少 128 次预热。计时窗口只含一张图，换算为单次派发微秒。记录 ring、warm、复用距离和 AUTO 工作点。小问题可能因环上限驻留缓存。不要自行锁频、延长预热、删除慢样本。
4. 保留 samples.csv、summary.json 和失败日志。每个实现检查首尾槽共 2×M×N 个输出、padding 和原精度阈值。验证 samples_us 有限且为正、长度正确、median_us 等于重算中位数。只比较完全一致的规格。整核 TFLOPS 为 `2*M*N*K / median_us / 1e6`。
5. 定义 `ratio = ours_us / min(可用外部实现的中位耗时)`。小于 1 记为领先，1 至 1.10 记为逼近，超过 1.10 必须暂停进入第 7 节。10% 是本研究的操作定义，微小差异不代表统计显著。历史复测对照 previous 不参与外部排名。

在第 4 节后用下列命令核对单题。手动入口会打印结果，超限时返回 10。

```bash
python3 -B - "$study" "$id" "$job" <<'PY'
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).parent))
from llm_study import serial, table
key, job = sys.argv[2], Path(sys.argv[3])
r = table.inventory()[key]
arms = ["ours", "hipblas"]
if r["dtype"] != "fp32":
    arms.append("rocwmma")
if serial.use_llama(r):
    arms.append("llama.cpp")
p = serial.panel(job/"external/summary.json", r, arms, 24)
w = json.loads((job/"search/summary.json").read_text())
assert p["candidates"]["ours"]["sha256"] == w["co_sha256"]
times = table.validate(r, p)
ours = times.pop("ours")
best = min(times, key=times.get)
print(key, ours, best, times[best], ours/times[best])
if ours > 1.10*times[best]:
    raise SystemExit(10)
PY
```

**故障必须分流。** HIP 700、页错误、数值错误、ABI 漂移、无有效候选时停止，不发布失败结果。保留内核日志、失败轮次、arm、slot、地址范围和 CO 哈希，禁止直接重放故障二进制。只有 search.py 能严格归因的 `b128_guard_v1` 拒绝可隔离同几何的全部排程，作废该次筛选和确认并从头重测。恢复前用 `serial.py --cpu-only --resume-guard "$job" --work "$casework"` 检查原始目录、最新设计证据和编号。此恢复入口只适用于已归档设计的串行任务。不得为通过测试关闭保护或修改阈值。

## 6. 逐题执行整套研究

**默认先用不发布的路径。** 任务要求复刻原研究时，由主管安排子代理逐题执行，另一个子代理负责修复，主管审查可迁移性、故障处理和最终交付。只有一名执行者占用 GPU。每次交接写明问题 ID、源码版本、命令、实验目录、赢家与最快外部耗时、是否已释放 GPU。CPU 侧可以并行分析，不能在正式运行中修改同一快照。

### 不发布的全量复现

默认队列遇到已有面板会跳过，`selected 0` 仅说明队列为空。要重跑全部已测问题，应逐条显式指定 ID。以下示例按审计表恢复预算，单题使用独立工作目录。先用 `LIMIT=1` 检查环境。去掉 LIMIT 才跑全量。可用 `START=序号` 从中断问题重新开始，序号从 1 起算。不要同时启动第 4 节的手动任务。

```bash
cd "$gen"
LIMIT=1 python3 -B - "$study" "$work" <<'PY'
import csv, json, os, subprocess, sys, tempfile
from pathlib import Path
study, work = map(Path, sys.argv[1:])
sys.path.insert(0, str(study.parent))
from llm_study import serial, table
problems = table.inventory()
with (study/"final-audit.csv").open() as f:
    rows = list(csv.DictReader(f))
assert len(rows) == len(problems) and {r["problem_id"] for r in rows} == set(problems)
start = int(os.environ.get("START", 1))
limit = int(os.environ.get("LIMIT", len(rows)))
assert 1 <= start <= len(rows) and limit > 0
def run(script, *args):
    subprocess.run([sys.executable, "-B", study/script, *args], check=True)
for i, row in enumerate(rows[start-1:start-1+limit], start):
    key = row["problem_id"]
    r = problems[key]
    base = Path(tempfile.mkdtemp(prefix=f"case-{i:03d}-", dir=work))
    print(i, key, base, flush=True)
    run("serial.py", "--cpu-only", "--problem", key, "--count", row["designs"], "--work", base)
    job, = base.glob(key+"-*")
    run("search.py", job/"compiled", job/"search")
    ggml = serial.use_llama(r)
    run("rematch.py", job/"search", "--rounds", "24", "--out", job/"external",
        *(["--llama"] if ggml else []))
    names = ["ours", "hipblas"]
    if r["dtype"] != "fp32":
        names.append("rocwmma")
    if ggml:
        names.append("llama.cpp")
    p = serial.panel(job/"external/summary.json", r, names, 24)
    w = json.loads((job/"search/summary.json").read_text())
    assert p["candidates"]["ours"]["sha256"] == w["co_sha256"]
    times = table.validate(r, p)
    ours = times.pop("ours")
    ratio = ours/min(times.values())
    print(i, key, w["winner"], ours, times, ratio, flush=True)
    if ratio > 1.10:
        raise SystemExit(10)
PY
```

此段只检查外部 1.10 门槛，不检查相对旧版的性能变化。若要求逐题无回退，保持 LIMIT=1，按第 7 节完成同场对照再把 START 前移一题。中断时保留序号、问题 ID、输出目录、版本和失败原因。若已完成搜索且仅缺外部面板或历史对照，先核对原目录的证据和哈希，从缺失的独立面板继续，不能重新搜索挑更快结果。出现故障或超限时按第 5、7、8 节执行，恢复时仍从原题开始。

此段用于已有问题的临时复测。不会更新 Git、交付文件或正式成绩。原最终预算分布为 123 题 × 4、5 题 × 12、6 题 × 32。这里的数量指设计数，单个设计可生成多套排程。历史上还试过 64 个设计。新代码可能改变候选排序和数量，实测也会随环境波动。要复现旧二进制请走第 3 节。要复查某阶段生成过程，应在隔离副本中核对该阶段的 source_commit、子模块和命令，旧分支可能保留迁移前路径。不要把历史 Mode 2 故障 CO 带回真机。

### 有发布授权时使用串行器

[serial.py](llm_study/serial.py) 的 `--run` 会真实提交并推送。运行前检查用户授权、当前目录结构、工作区、远端和分支。代码当前限定 `codex/llm-gemm-generality`，并检查本地 HEAD 与 origin 跟踪引用一致。原研究分支可能早于本次目录迁移。不要为通过检查盲切旧分支、硬重置、强推或删掉 guard。若当前分支不匹配，用上面的临时流程，按获授权的分支策略单独归档。正式发布前先确保目标分支确实含当前脚本与路径。

```bash
git -C "$repo" branch --show-current
git -C "$repo" status --short
python3 -B "$study/serial.py" --help
# 仅在已获授权并满足上述发布条件时执行下行
# python3 -B "$study/serial.py" --run --problem "$id" --count 4
```

默认未测队列会跳过有独立设计或验证记录的题。它也会在发现旧的超限结果时停止。用 `--problem` 指定单题重跑，`--family dense` 或 `--family decode` 限制类型，`--limit` 限制数量，`--deadline` 为开始下一题前检查的 Unix 秒。退出码 10 表示外部面板已归档但性能未达标，不能当成崩溃或直接跳过。

串行器依次发布设计与编译回执、必要的拒绝证据、筛选与确认、外部对照与网页。沿用原研究的逐阶段提交要求时，代码修复、知识更新、Peek 回归和最终交付也应分别提交并推送，显式指定相关路径。推送失败先核对本地提交与远端状态，不重跑已完成的计时来覆盖记录。

## 7. 单题没达标时如何处理

严格按“测量 → 分析 → 子代理修复 → 主管审查 → 独立回归 → 原题复测”循环。达到外部目标且没有未解释的内部明显回退后再进入下一题。不要以通过 10% 门槛代替检查旧版是否更快。

1. **排除比较错误。** 核对输入和输出精度、LD、布局、派发、CO、打包开销、预热、时钟、地址复用和候选顺序。若两版十分接近，先做 A/A，再用 `rematch.py 新搜索目录 --previous 旧搜索目录 --rounds 24 --out 新目录` 同场交错复测。兼容时加 `--llama`。仅使用已验证安全且规格一致的两个搜索目录。不同版本的元数据多出字段也会触发不兼容，不能伪造元数据绕过检查。
2. **先看 Coreloop。** 对 dense 逐稳态 K 片段统计动态 WMMA、全局包、DS 写读、排列、屏障和 wait，区分有效 lane 与发射次数。核对每轮 MAC 数、寄存器占用、LDS、活跃 wave 和网格尾部。静态计数不能当成硬件忙碌率。Decode 用 dot2 归约、DPP、访存和写回分析，外积无 WMMA。独立计时 [core_check.py](llm_study/core_check.py) 只适用于满足原 baseline 约束的紧凑 FP16 RCR、单次驻留等场景，不能直接传扩展目录。超出探针范围时注明缺测。
3. **区分搜索和设计。** 同几何不同指令顺序差异大，查队列、依赖、发射和筛选稳定性。同几何普遍慢，查分块、重复读、有效生产 lane、缓冲深度、TG 顺序和访存工作集。主循环正常而整核慢，再查参数加载、首填、排空、输出转换、C 转存与写回。小问题还需检查启动和整卡覆盖率。
4. **先扩现有预算，再改生成器。** 按证据从 4 扩至 12、32，必要时 64 或 80。检查 manifest 中实际覆盖哪些几何。不要把扩大后的结果称为默认预算。保留每次失败与对照，禁止跨面板挑最短时间。
5. **复用通用经验。** 阅读 [grid](../../kernel_gen/gemm/knowledge/grid.md)、[pipeline](../../kernel_gen/gemm/knowledge/pipeline.md)、[epilogue](../../kernel_gen/gemm/knowledge/epilogue.md) 和 [isa](../../kernel_gen/gemm/knowledge/isa.md)。RRR 可跨 K16 合并转置。大权重对比 M 快变与 N 快变、K32 配对读和按缓存线错开 K 起点。小网格试 4/8 槽预取。重复半波读可试 wave 私有 LDS，在本轮最后一条读取完成后穿插下一轮发布。解码可按 TG 轮转完整 K 块。所有轮转都要证明无遗漏、无重复、处理回绕并通过原数值标准。
6. **主管审查过拟合。** 要求子代理给出机制、资源推导、同构开关对照和失败样本。拒绝按模型名、问题 ID、特定 MNK、特定赢家或历史名次分支。硬件常量从 profile 获取。至少覆盖清单外形状、其它精度或带 padding 的步长，并测不适用或退化情形。保留原方案可选。只把跨形状成立的规律写入知识库，实验数字留在本目录。已知局限写入 [known_issues](../../doc/known_issues.md)，后续计划写入 [todo_list](../../doc/todo_list.md)。

### 历史胜者同场对照

明确获得 GPU 执行权、通过第 3 节校验并完成新搜索与独立外部面板后才执行。设 `id` 和 `job` 为当前题 ID 与日志中对应的含 search、external 的工作目录。先用相同新胜者构造 A/A，再用历史胜者作 previous。手动审核 A/A 后再执行第二段。两段都使用新的输出目录，previous 只用于回归审查。

```bash
paired=$(mktemp -d "$work/paired.XXXXXXXX")
extra=()
ggml=$(python3 -B - "$study" "$id" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).parent))
from llm_study import serial, table
print("llama" if serial.use_llama(table.inventory()[sys.argv[2]]) else "no")
PY
)
if [[ "$ggml" == llama ]]; then extra=(--llama); fi
python3 -B "$study/rematch.py" "$job/search" --previous "$job/search" \
  --rounds 24 "${extra[@]}" --out "$paired/aa"
```

核对 A/A 的两组 CO、启动参数、槽位、预热和逐轮分布。若不稳定，按 gfx1100 测量规则先调查，不能以 A/A 波动作为放宽门槛的理由。

```bash
python3 -B "$study/rematch.py" "$job/search" --previous "$controls/$id" \
  --rounds 24 "${extra[@]}" --out "$paired/ab"
python3 -B - "$study" "$id" "$job/search" "$controls/$id" "$paired" <<'PY'
import sys
from pathlib import Path
study, key, new, old, root = sys.argv[1:]
sys.path.insert(0, str(Path(study).parent))
from llm_study import serial, table
r = table.inventory()[key]
names = ["ours", "previous", "hipblas"]
if r["dtype"] != "fp32":
    names.append("rocwmma")
if serial.use_llama(r):
    names.append("llama.cpp")
for stage, previous in (("aa",new), ("ab",old)):
    p = serial.panel(Path(root)/stage/"summary.json", r, names, 24)
    for name, run in (("ours",new), ("previous",previous)):
        w = serial.data(Path(run)/"summary.json")
        arm = p["candidates"][name]
        serial.check(arm["sha256"] == w["co_sha256"] and arm["symbol"] == w["kernel"]
                     and all(arm[k] == w[k] for k in ("grid","threads")), "wrong winner")
    times = table.validate(r,p)
    ours = times.pop("ours")
    before = p["arms"]["previous"]["median_us"]
    ratio = ours/min(times.values())
    print(stage, key, "ours_us", ours, "previous_us", before,
          "internal_delta_pct", 100*(ours/before-1), "external_ratio", ratio)
    if ratio > 1.10:
        raise SystemExit(10)
PY
```

table.validate 只返回外部实现与 ours，previous 必须从原始 arms 读取。即使脚本返回零，也要逐题审查内部差值与 A/A 波动。差异不确定时保留原始证据并注明未确认。不得用不同时间的两份独立面板直接认定新旧版本优劣。

### 可选的同环境补充确认

原搜索的初筛和确认只测本批候选。独立外部对照增加库实现，Host 和相邻负载可能改变。复现中出现过原确认赢家在双向同场对照均慢于另一名本批入围者的情况，同 CO 换槽也有偏差。若第 7 节独立复测发现内部回退，或有候选槽位敏感的证据，先保留失败样本、原决赛和独立面板，记录触发原因并预先声明增加此项预算。该诊断路径不改变默认资格、判定阈值、发布和故障规则，也不能用于绕过原面板超限。未取得 GPU 执行权时只可离线验证已有补充确认目录。

使用同一源码快照与全新生成的 job，完成第 4、5 节。以下代码只读本批 compiled 和 search，不读取旧赢家、外部面板成绩或历史候选。令 F 为进入原确认的实际汇编数量。新增 F 份 24 轮 S6 面板，加入与外部对照相同的库实现，按原确认顺序循环移位，每个候选在每个候选槽出现一次。每个候选按全部 24×F 个原始样本的中位数升序排名，同分保留原确认的入场顺序。外部实现不参与排名。任一面板失败、缺失或身份校验不通过即停止，保存日志和失败目录。随后另开一份 24 轮单赢家外部面板，不能将补充确认用作验收成绩。

```bash
context=$(mktemp -d "$work/context.XXXXXXXX")
python3 -B "$study/context_confirm.py" "$job" "$context/search" --gpu
python3 -B "$study/context_confirm.py" "$job" "$context/search"
extra=()
ggml=$(python3 -B - "$study" "$id" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).parent))
from llm_study import serial, table
print("llama" if serial.use_llama(table.inventory()[sys.argv[2]]) else "no")
PY
)
if [[ "$ggml" == llama ]]; then extra=(--llama); fi
python3 -B "$study/rematch.py" "$context/search" --rounds 24 "${extra[@]}" --out "$context/external"
```

仅在执行第 5 节单题核验和第 7 节同场对照的代码块时临时使用 `job="$context"`。完整保存原 job 路径和两套证据，分别报告原结果、补充确认的额外测量数与结果、独立外部对照和内部回退审查。不要跨面板择快，不替换原 search 的摘要或直接发布补充输出。

### 新批次预声明扩大补充确认

当初筛与确认顺序反转、入围边界附近波动较大时，可为下一次独立实验预先扩大补充确认。先保留原失败及其全部面板。不得对已有 job 事后启用，不能重排已测外部结果。以下命令要求 job 尚不存在，声明时创建它，并绑定唯一的补充确认位置。

```bash
experiment=$(mktemp -d "$work/expanded.XXXXXXXX")
job="$experiment/job"
context="$experiment/context"
mkdir "$context"
python3 -B "$study/context_confirm.py" "$job" "$context/search" --declare-expanded
```

按第 4 节在已创建的 job 下新生成 compiled 和 search。保留普通 8 轮初筛及至多 4 名的 24 轮确认。此时不要对原确认赢家运行外部验收。随后执行

```bash
python3 -B "$study/context_confirm.py" "$job" "$context/search" --expand-screen --gpu
python3 -B "$study/context_confirm.py" "$job" "$context/search" --expand-screen
```

补充确认保持原确认入场顺序，按 CO 摘要去重并保留首项。记其数量为 U。再按本批初筛排名顺延至多 U 个不同的合规汇编 CO。实际入围 G 至多为 2U，运行 G 个 24 轮候选槽轮换面板，使用全部样本中位数定胜者，同分按入场顺序。G 从 4 扩至 8 时，补充面板从 4 增至 8，汇编计时样本从 384 增至 1536，另有每面板 24 轮库对照及预热。以上均为新增预算。按上一小节的 rematch 命令只对已冻结的补充赢家独立验收一次，再执行第 5、7 节核验与同场对照。失败即保留，不能改用原确认赢家或更换面板。

### 可选的 TG 波数分层确认

在全新批次中，可将上一节的声明和两次确认参数分别换成 `--declare-waves`、`--expand-waves --gpu` 和 `--expand-waves`。保留扩大确认的全部前缀，按本批合规汇编初筛排名，为尚未覆盖的每种 TG 波数（线程数除以 32）追加首个不同 CO。追加 D 项后面板数 H=G+D，汇编计时样本为 24×H²。所有面板仍使用相同外库、预热和 24 轮协议。

每轮将各汇编耗时除以同轮最快汇编耗时，汇总所有轮换的 24×H 个相对值，以升序第 18×H 个值（75 分位）最小者获胜，同分保留入场顺序。摘要记录每项波数、相对值中位数、75 分位、最大值和原始耗时中位数。该分数衡量同场相对稳定性，不能代替独立外部验收或第 7 节回退审查。禁止在同一批次切换选核规则。

## 8. 代码或指导修改后的双重回归

先运行受影响的 CPU 测试并审查 diff。由另一名子代理在同一版本的隔离副本运行默认 Peek Perf。冻结源码、子模块和工具摘要，确认没有并发编辑。**online fresh 会归档该副本 S0 至 S7 的受管 out，包含 S6 构建缓存。** 不要对正在跑固定问题的目录执行，也不要把研究用的 mlop/gemm/out 当成生成器清理目录。中断恢复依照生成器的 [AGENTS.md](../../kernel_gen/gemm/AGENTS.md)。

在单独的 Bash 会话中进入隔离副本根目录，重新设置路径，避免 PYTHONPATH 指回旧仓库。使用默认参数，不传固定 MNK 或历史种子。

```bash
cd gfx1100/kernel_gen/gemm
export PYTHONPATH="$PWD:$PWD/S1_design:$(realpath ../..)"
python3 -B workflow.py online fresh --gpu
python3 -B workflow.py online verify
```

核对 S7_report/out/.generated 和 S5_isaOpt/out/hardware/manifest.json 的批次号、验证摘要及实际获胜 ID。将版本、批次、命令、试验数、SCLK、主循环标称 TFLOPS、实时外窗及折算吞吐、verify 输出保存在该题目录的独立 `peek-regression-<revision>.json`。原研究[末次回归](out/gemm_fp16fp32_128Mx8192Nx2048K_CRC/peek-regression-c7ceb0a2.json)为 1661 项、7896 周期、主循环标称 118.658 TFLOPS、实时外窗 7160 ns，按外窗折算 52.722 TFLOPS。依照[主循环双时钟协议](../../kernel_gen/gemm/S5_isaOpt/measure_core.md)，外窗含读钟开销且不含输出。整核时间与吞吐须另附同条件、未插桩原始 kernel 的独立测量证据，缺失时标明整核未验证。历史数据只用于事后比较，不作搜索输入。

若默认结果回退，先查协议、时钟和候选覆盖，再安排子代理修复，主管复审并重跑默认验收。通过后重新启动子代理，从原题的相同规格和可比预算开始重新生成、校验和对照。分别报告相对上一安全版本、最快外部实现及默认 Peek 的变化。不能用某一项的提升抵消另一项的回退。若安全约束使旧成绩不可完全复现，保留旧证据并明确量化差距。

## 9. 交付和审计

### 归档文件

回到第 1 节的工作会话。先确认 `$study`、`$ml` 和 `$gen` 均指向待发布的同一仓库。

按 [kernels.csv](kernels.csv) 的 directory 列定位。每个 `out/gemm_<输入类型><输出类型>_<M>Mx<N>Nx<K>K_<CRC或CCC>` 同时放置交付文件和历史证据。仅在冲突时追加 `_ld<lda>x<ldb>x<ldc>`。新增题先在 kernels.csv 注册唯一映射，不能让同 MNK 的不同步长共用目录。尚未登记时 table.result_dir 会临时使用 out/问题ID，登记后要迁移其历史文件并检查链接。

| 文件 | 必须保留的内容 |
|---|---|
| serial-design-NNN.json | 源码提交、编译命令、完整 candidates.json，含所有计划、路径、ABI、ISA 和哈希 |
| serial-rejected-NNN-XXX.json | 发生拒绝时保留原因、移除范围、原始错误和作废记录 |
| serial-search-NNN.json | 实际筛选、确认、赢家、调度模式和 CO 哈希 |
| panel-NNN.json | 独立外部面板，含每轮原始样本、库版本、设备、数值校验与耗时 |
| host.cpp、符号名.s、run.sh | 对应当前交付的固定 Host、recommended.s 的字节副本和可执行验证脚本 |

NNN 取目录中 panel 和 serial-design 最大编号加一，三位补零，不覆盖旧文件。手动归档时，按 serial.py 的 run_one 字段和校验逐阶段构造回执。在 scratch 的 CO 还存在时调用 table.py 的 `--archive 问题ID 外部summary.json NNN`。不要把历史 JSON 的 /tmp 路径当成持久依赖。若当前只做复测，不要默默改动正式交付。

**串行器不会自动复制交付三件套，也不会自动刷新 kernels.csv、final-audit.csv 或 RESULTS.md。** 正式接受新赢家后，执行以下操作。

1. 用 winner.kernel 命名 `.s`，复制 `search/recommended.s`，不要用候选名代替真实符号。从 S6_bench/external/fixed.cpp 复制当次 Host，核对 panel.benchmark.source。以现有 run.sh 为模板，替换符号、MNK、布局、输入输出类型、三个 LD、grid 和 threads，保留可执行位。不得去掉保护参数。运行脚本后检查已交付汇编重新链接的 CO SHA256。
2. 更新 kernels.csv 的目录、汇编文件名、winner 和 co_sha256。保留旧提交以便追溯。除非另有要求，不提交编译目录、二进制、缓存或整个临时搜索树。
3. 运行下列命令重建性能表和网页。table.py 采用最新编号的有效面板，不从历史挑最好成绩。final-audit.csv 以 performance.csv 为基础，另取最快外部、相对耗时变化百分比、winner、grid、threads、sched_mode、设计数、有效 ASM 数、source_commit、co_sha256、初筛与确认轮数、ring。核对每个字段后同步更新 [RESULTS.md](llm_study/RESULTS.md)。

```bash
python3 -B "$study/table.py"
python3 -B "$study/report.py"
```

### 无 GPU 的交付一致性检查

从第 1 节保留的 `$ml` 开始。脚本只读归档，不依赖临时二进制。它核验交付源码和已记录的 CO 身份。要证明本机重编 CO 相同，还需执行第 3 节的编译检查。

```bash
python3 -B - "$ml" <<'PY'
import csv, json, sys
from hashlib import sha256
from pathlib import Path
ml = Path(sys.argv[1])
sys.path.insert(0, str(ml))
from llm_study import table
def rows(path):
    with path.open() as f:
        data = list(csv.DictReader(f))
    by_id = {r["problem_id"]: r for r in data}
    assert len(data) == len(by_id)
    return by_id
def load(path):
    return json.loads(path.read_text())
def digest(path):
    return sha256(path.read_bytes()).hexdigest()
study = ml/"llm_study"
problems = table.inventory()
index = rows(ml/"kernels.csv")
audit = rows(study/"final-audit.csv")
perf = rows(study/"performance.csv")
assert problems.keys() == index.keys() == audit.keys() == perf.keys()
wins = close = 0
for key, r in problems.items():
    entry, record = index[key], audit[key]
    folder = table.result_dir(key)
    panel = sorted(folder.glob("panel-*.json"))[-1]
    assert table.evidence_path(panel) == record["evidence"] == perf[key]["evidence"]
    data = load(panel)
    times = table.validate(r, data)
    ours = times.pop("ours")
    best = min(times.values())
    assert data["rounds"] == 24 and ours <= 1.10*best, key
    assert abs(float(record["ours_us"])-ours) <= 1e-6
    wins += ours < best
    close += ours >= best
    search = load(panel.with_name(panel.name.replace("panel-", "serial-search-")))
    design = load(panel.with_name(panel.name.replace("panel-", "serial-design-")))
    w = search["winner"]
    assert search["screen"]["verified"] and search["confirm"]["verified"]
    assert (search["screen"]["rounds"], search["confirm"]["rounds"]) == (8, 24)
    assert w["sched_mode"] == 0 and w["winner"] == entry["winner"] == record["winner"]
    c = next(x for x in design["manifest"]["candidates"] if x["name"] == w["winner"])
    assert digest(folder/entry["assembly"]) == c["flat"]["sha256"]
    assert digest(folder/"host.cpp") == data["benchmark"]["source"]
    assert (folder/"run.sh").stat().st_mode & 0o111
    assert c["co_sha256"] == c["flat"]["co_sha256"] == w["co_sha256"]
    assert w["co_sha256"] == record["co_sha256"] == entry["co_sha256"]
    assert w["co_sha256"] == data["candidates"]["ours"]["sha256"]
    for stage in ("screen", "confirm"):
        assert search[stage]["candidates"][w["winner"]]["sha256"] == w["co_sha256"]
print("problems", len(problems), "faster", wins, "within 10%", close)
PY
```

原研究检查结果为 134 个问题、125 个严格领先、9 个在 10% 内，最大耗时比约 1.0963。复测时如实报告变化，禁止调整阈值、硬编码赢家或删掉失败实验以匹配历史数字。最终答复中列出源码版本、设备和协议、未覆盖范围、回归差距、交付目录及尚未解决的问题。

扩展排程复现和历史对照限制见[独立复现记录](llm_study/reproduction/README.md)。
