---
name: wmma-interleave-gfx1100
description: gfx1100 RDNA3 WMMA 实验采集、原始数据分析与实验性模型；性能预测尚未通过验收。
---

Validation status: **experimental**. See references/acceptance.json.


# gfx1100 WMMA 本机实验

适用 gfx1100 / RX 7900 XTX、wave32、launch 默认调度模式。无 VGPR MSB 分页或 TDM。
SCHED_MODE 存在（hwreg 26）；旧 LLVM 助记名探测不等于硬件支持探测，详见 references/theory/execution.md。

## 验收状态

本次有效计时用例 6126；逐拍一致率 41.7%，随机留出集 7.5%。
模型仍为 experimental，未达到 90% 的项目验收线。独立 WMMA/v_add_f32 已接入共享队列；
IU4 入口相位、依赖 VALU 和内存混排仍不准确。query / sim / optimize 仅用于研究候选，
不能据此宣称最优或预测实际收益。优先分析原始 trace，再用 replay 实测对比。

## 资料与实测

- references/wmma-patterns.md / .json：WMMA 数据与正确性距离。窗口容量有具体探针上下文，不代表任意混排。
- references/verification.md：理论和汇编检查结果。
- references/theory/：操作数、lane 复制和等待方法。
- references/other-instructions.md：实验性模型参数，未标定的机制已关闭。

WMMA 支持 6 种基础 16×16×16 指令，当前包含默认修饰符与 C=0，共 12 类。
wave32 的 A/B 需要在两个 16-lane 半波间复制；FP16/BF16 各 8 VGPR，IU8 各 4，IU4 各 2；C/D 各 8。

## 用法

在自学工程根目录运行（本 skill 的 scripts 只带运行时参数，不带完整 raw）：

```bash
python3 -B -m selfstudy.gfx1100.pipeline --dry
python3 -B -m selfstudy.gfx1100.smoke
python3 -B -m selfstudy.gfx1100.study
python3 -B -m selfstudy.gfx1100.analyze wmma_steady
python3 -B -m selfstudy.gfx1100.evaluate --worst 10
python3 -B -m selfstudy.gfx1100.replay base.s candidate.s --save /tmp/gfx1100-ab.json
```

CPU 工具可通过 `PYTHONPATH=<本 skill>/scripts` 使用：

```bash
python3 -B -m selfstudy.gfx1100.query --wmma f16 --nw 4 'salu*4' 'valu*8' --asm
python3 -B -m selfstudy.gfx1100.sim block.s --loop
python3 -B -m selfstudy.gfx1100.optimize block.s -o /tmp/candidate.s
python3 -B -m selfstudy.gfx1100.optimize block.s --check /tmp/candidate.s
```

优化校验只覆盖解析器建模的依赖，采用候选前还需实际程序的数值正确性测试。
重测使用 SELFSTUDY_RESULTS 指向副本；一次只运行一个 GPU 任务。修改代码和参数后从自学工程重新打包。
