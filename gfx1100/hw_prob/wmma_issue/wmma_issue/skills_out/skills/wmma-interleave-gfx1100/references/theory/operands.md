# WMMA 操作数与数值语义

依据：§4.6.5，PDF p.112（正文 p.103）；§4.6.9，PDF pp.119–122（正文 pp.110–113）；GPUOpen WMMA 文章及 LLVM 操作数检查。

六个基础 opcode 均执行 16×16×16 的 `D = A × B + C`，使用 VOP3P 编码。`__c0` 是工程为 C 使用 inline 0 创建的变体，不是额外六种硬件 opcode。

| 输入 / 输出 | wave32 A | wave32 B | wave32 C/D |
|---|---:|---:|---:|
| F16 → F32 或 F16 | 8 VGPR | 8 VGPR | 8 VGPR |
| BF16 → F32 或 BF16 | 8 VGPR | 8 VGPR | 8 VGPR |
| IU8 → I32 | 4 VGPR | 4 VGPR | 8 VGPR |
| IU4 → I32 | 2 VGPR | 2 VGPR | 8 VGPR |

A/B 的 lane 0–15 必须复制到 16–31；wave64 还复制到另外两个 16-lane 组。现有初始化让每个 lane 的同一 VGPR 值相同，满足复制约束，但不是任意矩阵布局的完整测试。wave64 的 C/D 分配不能沿用此表。

C 可以使用 inline constant，A/B 必须使用 VGPR；F16/BF16 的 C 常量复制到两个半字。16 位 C/D 由 OPSEL[2] 选择同一高/低半字，OPSEL[0:1] 对 WMMA 不起该作用。IU 类型的 NEG[0:1] 表示 A/B 的符号性。浮点 WMMA 只支持 round-to-nearest-even，且不产生 ALU exception。

WMMA 即使 EXEC 为零也不会被跳过，内部按全 lane 执行。优化器不能把它当作普通受 EXEC 屏蔽的 VALU；改变 EXEC 不会消除 WMMA 的寄存器读写或计算。新测试比较零/半 EXEC 与全 EXEC 参考结果。

普通 VGPR 编码上限为 v255，没有 gfx1250 的 MSB 分页；16×16×32 F16 WMMA 不属于本架构，由 LLVM accept/reject 检查确认。现有数值 smoke 覆盖 12 个基础/常量类，不代表所有 OPSEL、符号及饱和组合均已验证。
