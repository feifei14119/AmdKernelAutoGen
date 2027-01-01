# 起点与验收边界

2027-01-02 从已与 origin/main 一致的干净 main 创建 feature/agent-harness，起点 208563fc842ec8171182aa526588d44a3e910cc9。仅本地提交。Linux x86_64 7.0.0-44-generic，Python 3.12.3，ROCm /opt/rocm，RX 7900 XTX。五个子模块的 gitlink 以起点树为准。

[上轮证据](../../gfx1100/mlop/gemm/llm_study/reproduction/p0/README.md)记载 134 题最终 126 领先、8 逼近，第 95 题多次失败、部分诊断面板超限。历史 Peek 118.628 TFLOPS、7898 周期、7160 ns 是主循环，整核 8445.042 ns。原始交付早于起点提交，单独重验。公共检查 1205 项和 31 个子测试通过，硬件门槛 6/56，50 项未达。Mode 2 历史故障未确诊。禁止把继承的缺口视为已解决。

执行 gfx1100/AGENTS.md 的 AUTO 短预热，批前等 5 ms，至少 128 次向上取整到完整输入环，批内无额外等待。只在独占设备和可比工作点上交叉。保留失败与未决。实验目录只用于验证，禁止进入候选生成。
