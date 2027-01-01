# 实测经验（gfx1100）

理论阶段从手册、设计方图表和已有经验推不出、或资料之间有冲突的结论，由 Agent 写成测试用例（claims.json 的 `test`），在自学阶段上机自动判定。本文件列出全部判定结果、用例和原始数据，是这些问题的可信结论；资料与本文件不一致时以本文件为准。

状态：confirmed = 资料的说法成立；contradicted = 资料的说法不成立，**以实测为准**；unverified = 测试判定不了（前提不成立或数据不足），见说明。

共 2 条：contradicted 0，confirmed 2，unverified 0。

| 结论 | 状态 | 一句话 |
|---|---|---|
| [`execution.launch_mode_zero`](#executionlaunch_mode_zero) | confirmed | 当前本机 launch 默认 SCHED_MODE.DEP_MODE 读回为 0。 |
| [`operands.exec_forced`](#operandsexec_forced) | confirmed | WMMA 不因 EXEC 为零而跳过，内部对全部 lane 计算；零/半 EXEC 的测试结果应与全 EXEC 相同。 |

## execution.launch_mode_zero

- 资料结论：当前本机 launch 默认 SCHED_MODE.DEP_MODE 读回为 0。
- 来源：GFX11_Shader_Programming.pdf §3.4.8 p.53
- 状态：**confirmed**（资料的说法成立）
- 说明：手册定义 mode 0；launch 初值为待测的本机假说，不是手册保证。新测试显式读编号 26，并与常量 0/3 对照；结果不能回填旧 entry_mode=0xffffffff。
- 测试：结果逐位比对，SCHED_MODE -1

`read_mode`：

```text
s_getreg_b32 s60, hwreg(26, 0, 2)
<filler × k：v_nop>
v_mov_b32 v200, s60
// 比较 v200..v200；stale = 显式程序
```

| | 条件 | 实测 | 结果 | 含义 |
|---|---|---|---|---|
| 判定 | `read_mode.v_nop@k=0 == "ok"` | ok vs ok | ✓ |  |
| 判定 | `read_mode.v_nop@k=1 == "ok"` | ok vs ok | ✓ |  |

原始数据：

```text
read_mode    sensitive=True v_nop:0=ok,1=ok
```

## operands.exec_forced

- 资料结论：WMMA 不因 EXEC 为零而跳过，内部对全部 lane 计算；零/半 EXEC 的测试结果应与全 EXEC 相同。
- 来源：GFX11_Shader_Programming.pdf §4.6.9 p.120
- 状态：**confirmed**（资料的说法成立）
- 说明：默认 F32/F16 WMMA、三个初始化数据集、wave32，比较首/末 DWORD 的所有 lane；不声称覆盖全部 opcode 或全部输出元素。
- 测试：结果逐位比对，SCHED_MODE -1

`zero`：

```text
s_mov_b32 exec_lo, 0
v_wmma_f32_16x16x16_f16 v[64:71], v[8:15], v[24:31], v[64:71]
<filler × k：v_nop>
s_mov_b32 exec_lo, -1
// 比较 v64..v71；stale = 显式程序
```

`half`：

```text
s_mov_b32 exec_lo, 0x0000ffff
v_wmma_f32_16x16x16_f16 v[64:71], v[8:15], v[24:31], v[64:71]
<filler × k：v_nop>
s_mov_b32 exec_lo, -1
// 比较 v64..v71；stale = 显式程序
```

| | 条件 | 实测 | 结果 | 含义 |
|---|---|---|---|---|
| 判定 | `zero.v_nop@k=0 == "ok"` | ok vs ok | ✓ |  |
| 判定 | `zero.v_nop@k=1 == "ok"` | ok vs ok | ✓ |  |
| 判定 | `half.v_nop@k=0 == "ok"` | ok vs ok | ✓ |  |
| 判定 | `half.v_nop@k=1 == "ok"` | ok vs ok | ✓ |  |

原始数据：

```text
zero         sensitive=True v_nop:0=ok,1=ok
half         sensitive=True v_nop:0=ok,1=ok
```

