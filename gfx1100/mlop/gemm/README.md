# gfx1100 模型 GEMM 归档

[kernels.csv](kernels.csv) 将 [134 个固定问题](llm_study/final-audit.csv) 映射到实际目录、汇编文件、获胜排程和 Code Object SHA256。实验数据、搜索工具和[报告](llm_study/RESULTS.md)位于 [llm_study](llm_study/README.md)。历史 JSON 中的绝对路径及命令保留实验时的原始值。运行归档无需原来的临时目录。

目录沿用 [S7 的命名约定](../../kernel_gen/gemm/S7_report/AGENTS.md)。C 表示列下标连续，R 表示行下标连续。研究清单中的 rcr 对应 CRC，rrr 对应 CCC。同名问题以 `_ld<lda>x<ldb>x<ldc>` 区分步长。[out](out/) 下每个问题目录同时保存获胜的展开汇编、Host、可执行脚本和历次 JSON 记录。serial-design、serial-search 与 panel 的相同编号对应同一轮设计、搜索与同场复测。

在本目录运行示例

```bash
./out/gemm_bf16bf16_128Mx896Nx896K_CRC/run.sh
```

需要 gfx1100、AUTO 工作点、ROCm 和仓库的 rocWMMA 子模块。脚本在临时目录中组装、链接和编译，用两个轮换槽对照独立 GPU 标量参考校验输出，并检查地址错误标记。单轮时间只供运行检查。正式的 24 轮外部对比见[性能表](llm_study/performance.csv)。
