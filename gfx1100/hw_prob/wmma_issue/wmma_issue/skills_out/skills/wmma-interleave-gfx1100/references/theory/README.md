# gfx1100 理论依据与实测边界

2026-10-13 按新增 GFX11 Shader Programming Guide 重新整理。适用对象为 Navi31 / gfx1100、wave32、launch 默认模式；不套用 gfx1250 的独立 WMMA 窗口模型，也不采用 Medusa1-B0 的新布局。资料登记见 [SOURCES.md](../../knowledge/gfx1100/SOURCES.md)。

- [operands.md](operands.md)：矩阵形状、lane 复制、VGPR 宽度、OPSEL、EXEC。
- [execution.md](execution.md)：发射与执行、执行资源、SCHED_MODE、手册速率的边界。
- [wmma-hazards.md](wmma-hazards.md)：软件必须插入的间隔与硬件互锁；现有正确性数据。
- [dependency-and-waitcnt.md](dependency-and-waitcnt.md)：内存计数器、跨管线互锁、S_DELAY_ALU 与文档矛盾。
- [register-banking.md](register-banking.md)：GPR bank、operand gathering、source cache。
- [measurement-method.md](measurement-method.md)：ATT 口径、稳态与抖动、精度分母和隔离限制。
- [claims.json](claims.json)：逐条来源、核对方式、测试及证据。`derived` 是资料定义，`confirmed` 要区分汇编检查与硬件检查。

页码以 **PDF 物理页**为主，括号给出正文页。比如 §4.6.9.1 是 PDF p.122（正文 p.113）。本目录不分发手册全文。

本轮诊断见 [gfx1100 WMMA 低命中率分析](../../design_doc/15-gfx1100-wmma-diagnosis.md)。完整模型的逐拍命中率、限定场景的稳态间隔命中率、理论确认条数和统计置信区间是不同指标。现有完整模型仍为 experimental。

后续的共享队列模型与新留出验证见 [发射队列修复](../../design_doc/16-gfx1100-issue-queue-fix.md)。模型参数是实验解释，不将局部命中率扩展为任意混排的性能保证。
