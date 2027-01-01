# RDNA3 资料与接口依据

2026-10-12 阅读，以下是结论摘要，不复制原始资料。

- AMD GPUOpen, *How to accelerate AI applications on RDNA 3 using WMMA*：https://gpuopen.com/learn/wmma_on_rdna3/ 。章节 WMMA Overview / Loading elements into matrix fragments / OPSEL。wave32 的 A/B 在两组 16 lane 中复制；FP16/BF16 A/B 各 8 个 VGPR，IU8 各 4 个，IU4 各 2 个；C/D 各 8 个 VGPR。六种基础 16×16×16 指令，支持 wave32 和 wave64。16 位输出的 OPSEL 决定半字位置。
- 本机 ROCm 7.2 LLVM 汇编器：`/opt/rocm/llvm/bin/llvm-mc -arch=amdgcn -mcpu=gfx1100`。用于核对操作数约束与特性可用性；汇编通过不代表硬件结果正确。
- ROCm 7.2 ATT 接口：`/opt/rocm/include/rocprofiler-sdk/experimental/thread-trace/trace_decoder_types.h` 中 `rocprofiler_thread_trace_decoder_inst_t`。time + stall 表示 successful issue time；gfx10+ 的 duration 包含执行时间，不能把 time + duration 当作发射拍。
- 本机 `rocminfo`：Radeon RX 7900 XTX，gfx1100，wave32，GROUP pool 64 KiB。该记录用于环境说明，不能作为其他 RDNA3 型号的性能结论。

厂商旧 PDF 链接当前未取得有效 PDF；本次理论依据为上述已读公开文章、安装的接口说明和可复现的汇编检查。
