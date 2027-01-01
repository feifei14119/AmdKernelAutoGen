# gfx11 ttrace 时间轴补丁

在 AMD `rocprof-trace-decoder` 的 gfx11 Token 读取层修正 SQTT 分块时的时间损失。只在经本目录启动的进程中使用，系统 ROCm 保持原状。已验证 RX 7900 XTX（gfx1100，wave32）和 ROCm 7.2。gfx11 的其他芯片、固件或解码器版本尚未验证，建议先做同派发对照。

## 使用

从仓库根目录进入 `gfx1100/ttrace_patch`。需要 Git、patch、CMake、C++20 编译器和 ROCm 开发环境。默认 ROCm 根目录为 /opt/rocm，可以用 ROCM_PATH 指定。首次构建从 GitHub 获取固定版本。已有源码时可运行 `./build.sh /path/to/rocm-systems`，该 Git 仓库必须含指定提交，不要求切换分支。

```bash
./build.sh
./rocprofv3-gfx11 --att-target-cu 1 --att-simd-select 0 \
  --att-shader-engine-mask 63 -d /tmp/my-new-trace -- ./my_program
```

启动器自动添加 `--att` 和 `--att-library-path`，保留其余参数。请替换示例目标程序和输出目录，不要重复传入库路径。采集后照常打开 rocprofv3 的 ui_output。恢复原版直接用系统 rocprofv3 即可。**补丁库生成的 JSON 已经修正，不得再使用 att_raw.py 的 mapped 或其他 17 拍补偿。** 对既有 gfx1100 报告流程，可继续使用原版库和原有 Python 修正，两条路径任选一种。

- [源码补丁](gfx11-block-clock.patch) 只改动 gfx11parser.h、gfx11token.cpp。基于 [AMD rocm-systems 固定提交](https://github.com/ROCm/rocm-systems/tree/2a2c557f7bbce28e0430add6a742c05a2129bdc0/projects/rocprof-trace-decoder)，使用 V1 接口。
- [构建脚本](build.sh) 将固定提交导出到 build 子目录，应用补丁再编译。输出 `build/lib/librocprof-trace-decoder.so`，不需要 sudo。源代码目录、二进制和测试结果均未纳入版本控制。
- [启动器](rocprofv3-gfx11) 只对当前命令设置库路径。不要全局覆盖 LD_LIBRARY_PATH。
- [验证脚本](smoke.sh) 使用本仓库 gfx1100 的同派发时钟探针。构建和启动器不依赖该探针。

## 验证

空闲 RX 7900 XTX 上选择设备并使用新目录。该测试不改时钟策略，AUTO 动态调频可能影响跨派发比较。

```bash
HIP_VISIBLE_DEVICES=0 ./smoke.sh --gpu "$PWD/build/check-01"
python3 -B replay.py --require-patched --verify-windows build/check-01/trace
```

第二行只做离线重放。对每个 SE 的同一份 .att 分别调用原版和补丁版 V1 接口。核对 JSON 中所有 time + stall 与解码事件序列一致，再用 JSON 的 ISA 映射定位读钟指令。仅支持可信的本机归档，每个 SE 一条完整 Wave。普通 `python3 -B replay.py TRACE_DIR` 输出两套读钟事件位置，适用于同样格式的旧归档。只有 att_windows 探针目录具有 --verify-windows 需要的 ticks 布局。默认原版库来自 ROCM_PATH/lib，可用 --baseline 指定其他 V1 库。

2026-12-24 本机验证结果如下。控制组包括连续 WMMA、逐条排空、NOP 前后置等。按每个窗口第 5 次迭代和同次派发 192 波中位数比较，每项有 6 条 ATT 轨迹。低于表中精度时应保留原始数据复核。

| 数据 | 原版 | 补丁版 | 验收口径 |
|---|---:|---:|---|
| 真机控制组 | 36/264 | 264/264 | 周期与中位数相同 |
| 间隔组复采 | 217/528 | 528/528 | 周期与中位数相同 |
| 历史 GEMM 8 次派发 | 0/48 | 48/48 | 落在同派发最小和最大 SCLK 之间 |

GEMM 范围验收不代表逐波精确。原版为本机 ROCm 7.2 随附库，与固定提交不保证同版。

## 修正范围

Token 读取器有 64 bit 前瞻。若有效 Token 从 256 bit 块边界开始，且与上一有效 Token 之间有超过 4 bit 的 NOP 填充，则先把累计时钟推进 17 拍，再应用该 Token 的时间增量。快速读取、缓冲区尾部以及 realtime 记录均覆盖。此规则由本机实验推导，根因仍待 AMD 确认。补丁对使用该库的整个 gfx11 解码路径生效，未更改其他架构的解码器。

此处修正发射间距和等待所在的时间轴。通用 VALU_INST 短记录不包含 WMMA 执行长度，解码器默认净值依然可能为 1。请勿将它累加为矩阵忙碌时长。独立的 [WMMA 服务估计](../hw_prob/gpu_sim_prob/AttWindows.md) 保留在应用层，未硬编码进解码库。
