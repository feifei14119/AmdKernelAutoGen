# GEMM 语义与执行插件

先读 [GEMM 入口](../AGENTS.md)、[通用引擎约定](../../../asm_opt/AGENTS.md) 和[语义契约](doc/DesignDoc.md)。本目录负责操作身份、别名、附加证明、数值校验与测量适配。通用图、变换、候选生成、剪枝、预算和反馈归 asm_opt，独立确认与发布归 isa_opt。禁止按候选 ID、特定几何、缓冲深度、标签、寄存器号、指令图样或历史结果定制搜索。

## 修改前

1. 读[优化指南](../knowledge/README.md)，结合 [B 预排布](../knowledge/layout.md)、[分组](../knowledge/lds-pairs.md)、[预取](../knowledge/prefetch.md) 和 [ISA](../knowledge/isa.md) 核查实际地址、寄存器版本、隐式依赖、等待和计时边界。为可用策略保留原始对照与拒绝反例，区分仅有设计、生成成功和已在真机验证的状态。
2. 只接收显式计划和入队候选。Online 与 Offline 均从本批已验证的结构化、Flat 源和语义文件重建映射，核对 HIP、ASM、Flat 三份全量回执。缺失或漂移立即报告，禁止跨批次补证。旧模板的约束只用于[历史接口](doc/DesignDoc.md#历史模板接口)。
3. 从 GEMM 根用 `python3 -B` 执行。只写调用方指定的阶段输出或独立工作区。修改插件文件清单时核对相应的 Plugin.resources、工作流工具指纹及重放结果。

## 修改后

- 按[契约与回放](doc/DesignDoc.md#输出与校验)逐路径验证。软分组可以解开，硬依赖不能因模型、实测速率或可交换性削弱。只允许[全工作组字节证明](doc/LdsAlias.md)解除对应的自动 LDSGuard。普通硬边和带距离的边保持不变。
- 保持 [Mode 2](../../../doc/architecture.md#汇编调度模式与数据依赖)。普通重排固定 DEPCTR，专用变换必须重新证明。展开、重排后重放真实控制流、寄存器存活、DEPCTR 和普通计数器。VA 排空不提供 LDS 发布或 VMEM 完成证据。
- 按 [ISA 回归测试](../S5_isaOpt/doc/DesignDoc.md#回归测试)运行关联用例。涉及 ASM 生成时同时遵循 [ASM 指导](../S3_asm/AGENTS.md)。修改跨层契约时用真实 ASM 包运行完整离线测试和重放。修改映射时补充错误路径、版本覆盖及边界反例。
- 仅在用户授权时串行运行 GPU。核对[在线测量](doc/DesignDoc.md#测量能力)的逐次输出与计时 ABI。插件原样上报错误，禁止单独重测失败项。关闭常驻进程后再采集 ATT，按 [ISA 工作流](../S5_isaOpt/AGENTS.md)处理异常与验收。不得自动调用探针、AI 或发布结果。
