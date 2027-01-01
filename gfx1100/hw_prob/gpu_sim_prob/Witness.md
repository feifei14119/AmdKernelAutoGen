# 完整 U → V 的 VA_VDST(1) 反例探针

用途限定为 gfx1100 wave32 Mode 2 的**读源 WAR 反证实验**。该探针不参与排程、模型标定或生产端等待放宽。没有发现反例也不证明可提前退休，不允许据此放宽其它 RAW、WAW、未覆盖的 WAR、未证明的路径、其它阈值或任何异步等待。

## 实验前提

1. 每个符号是一个入口、一个出口、无分支直线程序。第一条进入 Mode 2。无 EXEC 写、无单次使用提示、无双发、无未初始化源。每个 VGPR 初始化批次最多 8 条后即完整排空。所有异步初始化在进入测量前已完成。每次仅一个 TG，固定 1/2/4/8 个完整 wave。全 EXEC 和 mode 在时钟前后各采一次，每 lane 输出供主机核验。
2. 第一个完整排空后的计时区间先后只有 U、V 两条 VALU，再插入 0/1/4/12 档 S_NOP 延迟，执行 D(0) 或 D(1)，用普通 DS 或 global 请求写入 U 的整组旧 A。V 绝不读取 A。计时至内存完成并完整排空 VA。计时以 HW_REG_SHADER_CYCLES 的低 20 位模差记录，包含等待、访存和排空，不能用于辨识某条指令的绝对时延。S_NOP 的档位表示编码意图，不保证实际经过等量时钟。
3. 普通组使用整字 v_add_nc_u32，U 读旧 A 和 C，V 读 X 和 U.D。矩阵组使用完整的 wave32 16×16×16 FP16 → FP32 累加，A、B、X 的每个 VGPR 放两个互异的正整数，相同分量在所有 lane 复制以满足两个半波复制要求。A 取 1…16，B 取 17…32，X 取 33…48。每个 lane 的 8 个初始累加器对应 49…56。正确结果为每项 C 分别加上 A·B，再加上 X·B，全部精确可表示；每个旧 A 分量都影响结果。替换输入按字、lane 和轮次生成，严格大于原 A。DS 先用完整等待的 VMEM→DS 写入每 lane 独占的地址，再读回。矩阵用两次 b128 覆盖 8 个 DWORD，普通组用一次 b32。两套物理布局在生成前检查无交叠。
4. 同址组 U.C = U.D = V.C = V.D，只能直接观察最终 V。独立输出组 V.D 与其余寄存器分离，同时检查 U、V 两版。**独立矩阵输出当前只编译核对**。它的 D(0) 与 D(1) 整对从真机入口排除。所有组都检查每 lane 的每个覆盖字、每个可观察结果字、模式、EXEC、时间字段和未写区哨兵。输出在每次发射前重置，完整原始值保留在 output.bin。
5. 对照符号的指令流每个 DWORD 都相同，只有 BF880F9F → BF881F9F 一位差别。源码生成器与反汇编逐条对应，独立核验真实 .note、.kd 描述符、入口地址、机器码和符号长度。每对共享相同数据地址和输入，以 AB/BA 交替、每轮洗牌。这里不声称 DRAM 冷缓存条件，无权根据它推出带宽或吞吐收益。

## 接入与产物

从 gfx1100 导入 hw_prob.gpu_sim_prob.witness。依赖 PyYAML 和 ROCm LLVM、hipcc。run(new_directory) 缺省只编译 4×128 个符号，生成的 host 也拒绝启动，返回 prepared。只能传尚未创建的路径。不要把 prepared 或 audited 视为测量成功。

正式采集需由上层持有 GPU 锁，显式指定 gpu=True，且提供独立静态复核回调。该回调必须对单符号真实源码及其 linked note/反汇编各做完整验证；模块不自行导入任何调度器。参考接线如下。

```python
from asm_opt.frontend import parse
from asm_opt.depctr import binary, war_proof

def audit(one, dump, name, note):
    proof = war_proof(parse(one))
    binary(dump, name, metadata=note)
    return bool(proof) == bool(int(name.removeprefix("probe")) % 2)
```

run(new_directory, gpu=True, samples=8, audit=audit) 准备 4×96 个符号，任何一份回调结果不是 True 都停止。独立验证全部通过才进入 HIP 测量。目录 manifest.json 记录顺序、原始文件与二进制哈希、行定义及阶段。cases 每行依次是类型、空间、布局号、同址标记、间距；case 编号除以 2 取整为行号，低位是 D 阈值。按每组 orders 的轮次、符号顺序、lane 顺序读取 output.bin，每条记录 32 个小端 DWORD，索引 0、8、16 对应被覆盖输入、原累加器位置和最终结果位置，24 至 29 为前后 EXEC、前后模式、起止时间，未写区域等于 0xa5a5a5a5。ticks.json 记录逐波模差。完整核验后状态为 no_counterexample_observed。任何异常都需隔离该次输出并检查原始记录和 ISA，不得把失败样本删除后再宣传通过。

仓库自带的静态核验回调与设备锁入口是 `python3 -B -m asm_opt.test.witness_audit --gpu --out "$d/witness"`，在 gfx1100 下运行。下一次采集须使用新目录。统计单位为独立重复，不把同一波的 lane 作为多次独立观测。门限 1 反例测试只用于否决已提出的证明。
