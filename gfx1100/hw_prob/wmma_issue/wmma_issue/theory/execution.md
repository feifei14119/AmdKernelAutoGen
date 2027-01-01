# 发射、执行与调度模式

依据：§1.4.1，PDF pp.31–32（正文 pp.22–23）；§3.4/§3.4.8，PDF pp.48/53（正文 pp.39/44）；§4.6.9–4.6.10，PDF pp.119–124；§5.1/§5.4，PDF pp.206–218。

## 发射不等于数学运算开始

SQ 仲裁发射后，指令先进入 GPR 读取 FIFO / operand gathering，收齐操作数后才执行。同一指令类型内部保持执行顺序，不同类型可以交叠。因此 ATT 中 WMMA 后一拍出现 VALU，只说明后者获准发射，不能证明它与 WMMA 同时执行或不消耗吞吐。

§4.6.9 将 WMMA 归于 VALU/DOT 数学硬件，并指出不能与 TRANS32 等运算共执行。上下文是 VALU 执行资源，不应把“anything else”扩展成所有 SALU、SMEM、LDS 都必然等待 WMMA 完成。跨类型等待由相应计数器/总线约束决定。

SQ 对 VALU、SALU/SMEM、VMEM（含 LDS）等类型分别仲裁；资源争用和执行吞吐限制实际速率。内部指令如 S_NOP、S_WAITCNT 不使用通常的 SALU 发射资源。不能从 SIMD 的峰值类型发射能力推出单个 wave 可任意共发射。

## 实验模型与资料结论的区分

当前 `issue_queue.py` 用有限队列携带 WMMA 与独立 v_add_f32 的服务开销，并保留循环的静态地址与累加器回用状态。F32/F16 的非空混排稳态 ATT tick 间隔为 `17 + VALU 数量 + 1`；早期的 ATT 接收不会消除后续回压。新增不等长窗口验证说明该模型可以组合不同穿插数量。

模型的容量 8、进入延迟 7、循环地址相位等数值来自本项目测量，不能当作手册规定或已识别的物理 FIFO 参数。F16 新留出集逐行匹配 2,897/2,962，IU4 留出集为 1,264/2,272；后者的入口相位仍不准确。内存、依赖 VALU 和其他指令路径尚未由这一状态机解释。详细适用范围、前后分母与证据见工程的 `design_doc/16-gfx1100-issue-queue-fix.md` 和 `results/wmma_queue_v3.json`。

## SCHED_MODE 更正

手册给出 SCHED_MODE 编号 **26**，DEP_MODE 为低两位：0 正常检查，1 expert，2 仅禁用 VA_VDST，3 保留。本机 LLVM 能汇编 `s_getreg_b32 s50, hwreg(26, 0, 2)`，以及数字编码的 setreg。

历史 claim `execution.no_sched_mode` 将 LLVM 拒绝 `HW_REG_WAVE_SCHED_MODE` 助记名解读为硬件无此寄存器，原结论保留并标为 contradicted。新 claim 独立核对数字编码及当前 launch 默认值。

现有 `target.json` 的 `sched_mode=false` 实际是**助记名探测失败**，不能证明寄存器不存在。探针仍沿用 launch 默认模式，不应把这个布尔值改为 true 后自动套用 gfx1250 的 mode 2。历史 hazard 的 `entry_mode=4294967295` 来自代码写入的占位数，不是 S_GETREG 的测量值；新测试的读回也不能倒填旧记录。

## 速率需要核对测量口径

§4.6.10，PDF p.124（正文 p.115）列出的 WMMA F16/IU8 issue cycles 为 32，IU4 为 16；不能静默把它们改成现有实测参数。当前批量发射的使用 VGPR C 的裸 WMMA ATT 稳态间隔是 F16/BF16/IU8 17、IU4 18（C=0 变体分别为 16、17）。手册执行资源占用、SQ 可缓冲的发射间隔、芯片修订及 trace 时钟的关系尚未完成校准。这两项标为 unverified 并记录差异；不直接认定手册错误，也不把差异全归结为二倍时钟。

§4.6.10 的 F64 32 拍与 §5.1.2 的 F64 16 拍也互相冲突，且 §4.6.10.3 说明 fuse 可以降低双精度速率。两条资料说法均保留为待核对项。独立指令探针的 ATT 速率不能自动成为所有混排的常量。

[同次采集校准](../design_doc/18-clock-domains.md) 在四 wave 工作组测到 F32←F16、VGPR C 的稳态服务为 34 sclk，尾部发射间隔为 17 ATT tick。独立混排和 IU4 说明两种量没有通用比例。
