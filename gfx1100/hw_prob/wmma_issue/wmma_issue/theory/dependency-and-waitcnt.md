# 依赖、等待与计数器

依据：§4.3.6–4.3.7，PDF pp.82–85；§5.3.1，PDF pp.210–214；§5.4.1，PDF pp.215–217。

| 计数器 | 主要跟踪对象 | 使用边界 |
|---|---|---|
| VMcnt | 向量 load、带返回 atomic | 数据可用；不同指令组的完成次序需分开考虑 |
| VScnt | store、不返回 atomic | 到 L2 的完成，用 `s_waitcnt_vscnt` |
| LGKMcnt | LDS/GDS、SMEM、消息；FLAT 也可能涉及 | LDS 与 SMEM 共享；SMEM 可乱序返回，使用 lgkmcnt(0) |
| EXPcnt | export/GDS 的寄存器读取、LDS direct/param load | 与普通 LDS indexed 的 LGKMcnt 区分 |
| VA_VDST | 已发射但未完成的 VALU | `s_waitcnt_depctr depctr_va_vdst(0)`；不只是某个 VGPR 的 RAW |
| VM_VSRC | 已发射、尚未读完源 VGPR 的向量内存指令 | WAR 保护；不是内存 load 的完成计数 |

正常模式的跨管线检查相当保守，通常不比较具体寄存器编号。§5.4.1.3 列出 VMEM/FLAT、LDS indexed 在发射前检查 VA_VDST。即使 LDS 指令不读 WMMA 的 D，也可能等在途 VALU/WMMA 完成。仅靠物理 VGPR 的显式 RAW 图不足以预测这种停顿。

VALU→VALU 和 WMMA→VALU 的结果就绪由执行端互锁处理；ATT 发射端不一定在消费者当场显示全部停顿。S_DELAY_ALU 是可选调度提示，正常模式下不是通用正确性必需项，也不能替代 WMMA D→A/B 的专门软件规则。其零开销共发射的例外在手册中仍有内部追问，不据此制定固定零周期参数。

SMEM 的 LGKM 增量存在手册内部矛盾：§5.3.1.1（PDF pp.211–212）按 DWORD 数描述；§5.3.1.2（PDF p.212）描述单 DWORD 加 1、更宽指令加 2。两条分别记为 hw/unverified。现有探针主要等 lgkmcnt(0)，两种说法在这个阈值下无法区分；需要直接读计数器或受控的非零阈值试验。当前不将任何一条当作精确计数建模依据。

wait-release 包含从发射到完成的排队、执行和等待开销。扣掉空载 wait 对照后得到的是观测值，不能无条件当作执行延迟或 forwarding 延迟。
