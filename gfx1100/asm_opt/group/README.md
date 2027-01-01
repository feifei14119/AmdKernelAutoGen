# gfx1100 操作组调度

公共模块只依赖 asm_opt 的 IR、依赖图和动作。[schedule](schedule.py) 处理组图和窗口，[macros](macros.py) 按调用位置克隆宏，[proof](proof.py) 处理特定 ISA 对的换序证明。调用者必须提供真实完整的图、不可拆分组及算子侧的路径验证，之后使用 harness.check_binary 和实机回归。默认 reorder.verify 的矩阵和循环限制保持不变。此证明只供显式组级路径调用。

## 重复窗口

`schedules` 从组 DAG 计算就绪顺序，窗口和暴露时间只影响候选优先级。`repeated_orders` 按节点角色序列、局部边和窗口参数匹配同构实例，将同一非恒等排列映射到全部实例及隔次出现的子集。操作名和指令 ID 属于各自实例，不能直接复制。映射结果仍是提议，须逐次检查真实硬边、寄存器和完整路径。测试见[重复窗口回归](../test/test_repeated_orders.py)。

## 允许域与依据

- 目标为 gfx1100 wave32。参考 AMD RDNA3 Instruction Set Architecture Reference Guide（2023-08-15）§7.9 的 WMMA 依赖规定和 GFX11 Shader Programming Guide §5.3 表 77 的软件等待条件。普通 ds_load_b128 与 LDS_PARAM_LOAD、LDS_DIRECT_LOAD 走不同规则。这里不支持后二者、不同 WMMA 类型或修改等待指令。
- 只接受普通 ds_load_b128 与另一个普通读或 [ISA 表](../isa.py) 中同一类型 WMMA 的换序。wave32 的 FP16 和 BF16 输入、FP32 累加形式均采用相同的 8 VGPR 操作数布局。拒绝类型混用和未识别形式。保留 WMMA 全序，不改变矩阵输出到后续矩阵输入的距离约束所需的相对语义。当前调用方额外证明 ACC 和 A/B 输入完全分离，矩阵结果仅作为同一输出的累加器和最终写回源。不能据此泛化到 D 直接作为后续 A/B 的程序。
- 每个物理读写元组无交叉冲突，DS 目的完全分离，所有值版本相同，不越过标签、固定指令、控制分支、写、同步或其他类型操作。只对已证明的普通读对放宽 ISA 的保守 Memory 边。插件的语义边不能放宽。循环携带的边保持原有跨轮控制顺序。
- 移动涉及的每个读必须沿所有后继路径在消费者、覆盖、部分 drain、barrier 或再次进环前到达完整 lgkmcnt(0)。记录每个完成点和受影响的读。请求总数和同步边界不变。未覆盖的操作、别名和等待条件保持拒绝。这里不预测发射周期。
- 正反用例见 [组级测试](../../kernel_gen/gemm/S3_asm/test/test_groups.py) 与 [真实回放](../../kernel_gen/gemm/asm_opt_plugin/test/test_gemm.py)。更广泛的 L2 变换必须另行验证。
