# 03 探针 kernel 与 ATT 测量

## 1. 探针结构（`kernel.py: Kernel.add_case`）

一个 kernel 装一批用例（默认 24 个），每个用例是一个独立循环：

```
  s_mov_b32 s32, 0                      ctrl：循环计数清零
  <setup 行>                            只执行一次的寄存器初始化
  <s_nop 0 × pad>                       对齐循环入口（取指实验）
L_case:
  W W                                   warm：让 WMMA 流水进入稳态
  <pre items>
  W  items(组 0)                        被测组
  W  items(组 1)
  ...
  W                                     sentinel：测最后一组对下一条 W 的影响
  s_wait_<cnt> 0 ...                    fence：body 用到的每个计数器清零，轮与轮互不影响
  s_add_co_i32 s32, s32, 1
  s_cmp_lt_u32 s32, <iters>
  s_cbranch_scc1 L_case
```

关键设计：

- **单 wave**：kernel 申请 196608 B LDS（超过 CU LDS 的一半），一个 CU 只能驻留一个 WG；
  ATT 只追踪一个 CU 的一个 SIMD，于是 trace 里就是一个 wave 的纯净时间线。
- **模式寄存器**：prologue 里 `s_setreg_imm32_b32 hwreg(HW_REG_WAVE_SCHED_MODE, 0, 2), 2` 设 Mode 2
  （硬件不检查 VALU→VALU 以外的依赖，所以所有时序都是“纯发射”行为）。新架构要确认对应寄存器。
- **寄存器约定**（`catalog.py` 文件头）：WMMA A/B 只读区、VALU/store 源只读区（值为 1.0 防 NaN/denorm 影响）、
  8 个累加器块、每个指令家族一个目的寄存器池（`_rot` 轮转），SGPR 同理；描述符（buffer V#、TDM D#）在
  prologue 里一次性建好、指向 kernarg 给的有效缓冲区。
- **无隐藏依赖**：家族内轮转目的寄存器，不同家族池不重叠，源只读 → 任意组合都没有数据依赖。
  测依赖的族用 `"!原始汇编"` 显式写寄存器（生产者 v160+、消费者 v128+、填充 v144+）。
- **累加器**：第 k 条 W 用块 k % 8，避免 WMMA 之间的 D→C 依赖；`acc_period=1` 专门测依赖链。
- **MSB 平衡**：用例里 `s_set_vgpr_msb_dst` 出现奇数次时自动补一条恢复，保证下一轮从页 0 开始。

## 2. 采集（`capture.py`）

1. `assemble`：`clang -x assembler -target amdgcn-amd-amdhsa -mcpu=gfx1250 -mcode-object-version=6` →
   `ld.lld -shared` → code object。
2. `capture`：
   ```
   rocprofv3 --att --att-simd-select 0 --att-target-cu <cu> --att-library-path <devel>/lib \
             --kernel-include-regex ^<name>$ --kernel-iteration-range [4-4] -d <dir> -- \
             runner <co> <name> <groups> 4
   ```
   - runner（`runner.cpp`）用 HIP module API 加载 code object，连发 4 次 launch；只解析第 4 次，cache 已热。
   - `groups` = 1024 个 WG，保证被追踪的 CU 一定分到 wave；`capture_retry` 在追不到时换 CU / 加 WG 数。
3. `timelines`：
   - `code.json` 给出每条代码行的虚拟地址；`llvm-objdump -d` 给出每条指令的地址；
     两者按顺序一一对应 → `addr2line`（发出的行数必须等于 objdump 条数，否则报错）。
   - wave 文件 `se*_..._wv*.json` 的 `instructions` 是 `[time, category, stall, duration, code_line]`；
     **发射拍 = time + stall**。
   - 按 `s_mov_b32 s32`（ctrl）和 `s_cbranch`（branch）切分成每轮迭代；丢掉头 2 轮、尾 1 轮；
     只保留与第一轮“形状”（行序列）相同的轮。
   - 每个位置取相对本轮第一条 W 的中位数，记录 min/max/stall 中位数；`iter_cycles` = 相邻轮起点差的中位数。
4. `case_view`：把没有 token 的行（`s_set_vgpr_msb`、`s_wait_alu`）也放进 rows（issue = null），
   并计算 `c`（相对最近一条 W）。

## 3. 对齐（`_align_cases`）

取指实验需要控制循环入口地址 mod 64：先不补 nop 汇编一次，读出每个用例入口地址，算出要补的
`s_nop 0` 条数（4 字节一条），再正式生成。

## 4. 真实块的探针化（`replay.py: prepare`）

把用户汇编当成 body 放进同样的循环，测稳态。为了能在探针 kernel 里安全运行：

- 与探针保留 SGPR（kernarg、描述符、循环计数）冲突的 SGPR 改名到空闲 SGPR；
- 所有内存描述符/基址（s_load 基址、buffer rsrc、global saddr、tensor 组）指向探针的有效描述符；
- 所有 DS/VMEM 地址 VGPR（按 MSB 换算的物理号）在循环前设为有效的 lane 地址；
- 数据 VGPR 保持任意值（时序与数值无关）；分支与标签去掉；
- 汇编器拒绝的行用 objdump 编码以 `.long` 发出。
- LDS 地址变成无冲突模式，所以原 kernel 的 bank 冲突不会复现。

同一次 replay 的所有变体在同一个 kernel、同一个 CU 上测，A/B 比较逐拍可比。

## 5. 新架构上要确认的

- 有没有逐指令的 trace（时间 + stall），格式和解码库在哪里；被追踪单元的粒度（CU/SIMD）。
- 单 wave 的手段（LDS、`max_flat_workgroup_size`、CU mask）。
- 调度模式寄存器、依赖检查语义；kernel 描述符字段（VGPR 上限、wave size、LDS 大小）。
- 指令编码长度（取指模型）、计数器名（`s_wait_*cnt`）。
