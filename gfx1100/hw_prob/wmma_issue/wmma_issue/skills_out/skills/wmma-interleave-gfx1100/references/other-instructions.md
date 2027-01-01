状态：experimental。以下模型参数尚未通过 gfx1100 逐拍精度验收；未标定的机制为关闭状态。

# 非 WMMA 指令逐类规则（自学生成，gfx1100）

> 由 `scripts/selfstudy/gfx1100/rules.py` 从学习模型（knowledge.json）与 WMMA 窗口实测自动生成，请勿手改；机器可读版本为同目录 `other-instructions.json`（schema `wmma-other-rules/1`）。

## 1. 每类指令放进 WMMA 窗口的容量（实测）

行 = 指令类，列 = WMMA 窗口组（与 wmma-patterns 第 5 节代号一致）。格内 `容量/+每多一条的拍数`：一个窗口里放这么多条不推迟下一条 WMMA，超出后每条把下一条 WMMA 推迟这么多拍。`0` = 一条都不能与 WMMA 并行；`>=8` = 放 8 条仍不推迟；`-` = 未测。VALU 类的容量指单独放该类时（与普通 VALU 槽规则相同时等于槽数）。容量对单一类成立；同一窗口里混放多类时不能简单相加，按 VALU 槽 + 第 2–4 节规则或用 query 模拟。有在途上限（第 2 节“在途”列）或队列的类，“每多一条”反映的是上限 / 队列满后的等待，取决于整段程序里的条数与间距，不能按窗口线性外推。

组代号：G1 = `wmma_f16_16x16x16_f16__c0`；G2 = `wmma_f16_16x16x16_f16`；G3 = `wmma_i32_16x16x16_iu4__c0`；G4 = `wmma_i32_16x16x16_iu4`

| 类别 | 类 | G1 | G2 | G3 | G4 |
|---|---|---|---|---|---|
| barrier | `barrier` | >=8 | >=8 | - | - |
| lds | `ds_load_b64` | - | 0 | - | - |
| nop | `s_nop0` | >=8 | >=8 | - | - |
| nop | `s_nop3` | 3/+0.5 | 3/+0.25 | 3/+4 | 3/+4 |
| nop | `s_nop7` | 1/+8 | 1/+8 | 1/+8 | 1/+8 |
| salu | `s_mov_b64` | - | - | - | 4 |
| salu | `s_mov_s96` | - | - | - | 4 |
| salu | `s_mul_i32` | - | - | - | 4 |
| smem | `s_buffer_load_b32` | - | 0 | - | - |
| wait | `s_wait_dscnt_idle` | >=8 | >=8 | - | - |
| wait | `s_wait_kmcnt_idle` | >=8 | >=8 | - | - |
| wait | `s_wait_loadcnt_idle` | >=8 | >=8 | - | - |
| wait | `s_wait_storecnt_idle` | >=8 | >=8 | - | - |

## 2. 每类指令的发射与完成属性（学习模型）

单元 = 模型中的发射单元（规则见第 3 节）；VALU 列为 rate / 能否与 WMMA 并行 / 结果延迟；访存列为 [第一条完成延迟, 连续完成间隔]；队列 / 在途见第 4 节参数。

| 类 | 示例 | 单元 | 子类 | 字节 | 计数器 | VALU rate/并行/延迟 | 访存完成 | 队列 | 在途 | SGPR |
|---|---|---|---|---|---|---|---|---|---|---|
| `barrier` | `` | barrier | - | 8 | - | - | - | - | - | - |
| `ds_add_u32` | `ds_add_u32 v0, v40 offset:16384` | lds | - | 8 | lgkmcnt | - | [16, 2] | - | - | - |
| `ds_bpermute_b32` | `ds_bpermute_b32 v160, v0, v40` | lds | - | 8 | lgkmcnt | - | [18, 3] | - | - | - |
| `ds_load_2addr_b32` | `ds_read2_b32 v[160:161], v0 offset1:32` | lds | - | 8 | lgkmcnt | - | [15, 2] | - | - | - |
| `ds_load_b128` | `ds_read_b128 v[160:163], v2 offset:0` | lds | - | 8 | lgkmcnt | - | [20, 1] | - | - | - |
| `ds_load_b32` | `ds_read_b32 v160, v0 offset:0` | lds | - | 8 | lgkmcnt | - | [14, 1] | - | - | - |
| `ds_load_b64` | `ds_read_b64 v[160:161], v2 offset:0` | lds | - | 8 | lgkmcnt | - | [18, 4] | - | - | - |
| `ds_store_b128` | `ds_write_b128 v2, v[40:43] offset:8192` | lds | - | 8 | lgkmcnt | - | [22, 1] | - | - | - |
| `ds_store_b32` | `ds_write_b32 v0, v40 offset:4096` | lds | - | 8 | lgkmcnt | - | [16, 2] | - | - | - |
| `ds_store_b64` | `ds_write_b64 v2, v[40:41] offset:8192` | lds | - | 8 | lgkmcnt | - | [20, 4] | - | - | - |
| `s_add_u32` | `s_add_u32 s48, s40, s41` | salu | - | 4 | - | 延迟 0 | - | - | - | sgpr_w |
| `s_and_b64` | `s_and_b64 s[48:49], s[40:41], s[42:43]` | salu | - | 4 | - | 延迟 0 | - | - | - | sgpr_w |
| `s_bfe_u32_lit` | `s_bfe_u32 s48, s40, 0x40004` | salu | - | 8 | - | 延迟 0 | - | - | - | sgpr_w |
| `s_cmp_lt_u32` | `s_cmp_lt_u32 s40, s41` | salu | - | 4 | - | 延迟 0 | - | - | - | sgpr_w |
| `s_cselect_b32` | `s_cselect_b32 s48, s40, s41` | salu | - | 4 | - | 延迟 0 | - | - | - | sgpr_w |
| `s_lshl_b32` | `s_lshl_b32 s48, s40, 2` | salu | - | 4 | - | 延迟 0 | - | - | - | sgpr_w |
| `s_mov_b32` | `s_mov_b32 s48, s40` | salu | - | 4 | - | 延迟 0 | - | - | - | sgpr_w |
| `s_mov_b64` | `s_mov_b64 s[48:49], s[40:41]` | salu | - | 4 | - | 延迟 0 | - | - | - | sgpr_w |
| `s_mov_s96` | `s_mov_b32 s96, s10` | salu | - | 4 | - | 延迟 0 | - | - | - | sgpr_w |
| `s_mul_hi_u32` | `s_mul_hi_u32 s48, s40, s41` | salu | - | 4 | - | 延迟 0 | - | - | - | sgpr_w |
| `s_mul_i32` | `s_mul_i32 s48, s40, s41` | salu | - | 4 | - | 延迟 0 | - | - | - | sgpr_w |
| `s_barrier` | `s_barrier` | seq | - | 4 | - | - | - | - | - | - |
| `s_nop0` | `s_nop 0` | seq | - | 4 | - | - | - | - | - | - |
| `s_nop3` | `s_nop 3` | seq | - | 4 | - | - | - | - | - | - |
| `s_nop7` | `s_nop 7` | seq | - | 4 | - | - | - | - | - | - |
| `s_wait_dscnt_idle` | `s_waitcnt lgkmcnt(0x0)` | seq | - | 4 | - | - | - | - | - | - |
| `s_wait_kmcnt_idle` | `s_waitcnt lgkmcnt(0x0)` | seq | - | 4 | - | - | - | - | - | - |
| `s_wait_loadcnt_idle` | `s_waitcnt vmcnt(0x0)` | seq | - | 4 | - | - | - | - | - | - |
| `s_wait_storecnt_idle` | `s_waitcnt_vscnt null, 0x0` | seq | - | 4 | - | - | - | - | - | - |
| `s_buffer_load_b32` | `s_buffer_load_dword s80, s[12:15], 0x0` | smem | - | 8 | lgkmcnt | - | [10, 1] | - | - | sgpr_w,sgpr_r |
| `s_load_b128` | `s_load_dwordx4 s[80:83], s[10:11], 0x0` | smem | - | 8 | lgkmcnt | - | [10, 1] | - | - | sgpr_w,sgpr_r |
| `s_load_b32` | `s_load_dword s80, s[10:11], 0x0` | smem | - | 8 | lgkmcnt | - | [10, 1] | - | - | sgpr_w,sgpr_r |
| `v_add_f32` | `v_add_f32 v128, v40, v41` | valu | core | 4 | - | 1/是/16 | - | - | - | - |
| `v_add_f32_e64` | `v_add_f32_e64 v128, v40, v41` | valu | core | 8 | - | 1/是/16 | - | - | - | - |
| `v_add_f32_sgpr` | `v_add_f32 v128, s40, v41` | valu | core | 4 | - | 1/是/16 | - | - | - | sgpr_src |
| `v_add_f64` | `v_add_f64 v[128:129], v[40:41], v[42:43]` | valu | dp | 8 | - | 1/是/32 | - | - | - | - |
| `v_add_nc_u32` | `v_add_nc_u32 v128, v40, v41` | valu | core | 4 | - | 1/是/16 | - | - | - | - |
| `v_cmp_gt_f32` | `v_cmp_gt_f32 vcc_lo, v40, v41` | valu | core | 4 | - | 1/是/16 | - | - | - | sgpr_vw |
| `v_cndmask_b32` | `v_cndmask_b32 v128, v40, v41, vcc_lo` | valu | core | 4 | - | 1/是/16 | - | - | - | - |
| `v_cvt_f32_f16` | `v_cvt_f32_f16 v128, v40` | valu | core | 4 | - | 1/是/16 | - | - | - | - |
| `v_dual_add_mul` | `v_dual_add_f32 v128, v40, v41 :: v_dual_mul_f32 v129, v42, v43` | valu | core | 8 | - | 1/是/16 | - | - | - | - |
| `v_exp_f32` | `v_exp_f32 v128, v40` | valu | trans | 4 | - | 1/是/4 | - | - | - | - |
| `v_fma_f32` | `v_fma_f32 v128, v40, v41, v42` | valu | core | 8 | - | 1/是/16 | - | - | - | - |
| `v_fma_f32_lit` | `v_fma_f32 v128, v40, 0x3f800001, v42` | valu | core | 12 | - | 1/是/16 | - | - | - | - |
| `v_fma_f64` | `v_fma_f64 v[128:129], v[40:41], v[42:43], v[44:45]` | valu | dp | 8 | - | 1/是/33 | - | - | - | - |
| `v_log_f32` | `v_log_f32 v128, v40` | valu | trans | 4 | - | 1/是/4 | - | - | - | - |
| `v_max_f32` | `v_max_f32 v128, v40, v41` | valu | core | 4 | - | 1/是/16 | - | - | - | - |
| `v_mov_b32` | `v_mov_b32 v128, v40` | valu | core | 4 | - | 1/是/16 | - | - | - | - |
| `v_mov_b32_lit` | `v_mov_b32 v128, 0x3f800001` | valu | core | 8 | - | 1/是/15 | - | - | - | - |
| `v_mul_f64` | `v_mul_f64 v[128:129], v[40:41], v[42:43]` | valu | dp | 8 | - | 1/是/32 | - | - | - | - |
| `v_mul_lo_u32` | `v_mul_lo_u32 v128, v40, v41` | valu | quarter | 8 | - | 1/是/2 | - | - | - | - |
| `v_nop` | `v_nop` | valu | vnop | 4 | - | 1/是/15 | - | - | - | - |
| `v_perm_b32` | `v_perm_b32 v128, v40, v41, v42` | valu | core | 8 | - | 1/是/16 | - | - | - | - |
| `v_pk_fma_f16` | `v_pk_fma_f16 v128, v40, v41, v42` | valu | core | 8 | - | 1/是/16 | - | - | - | - |
| `v_rcp_f32` | `v_rcp_f32 v128, v40` | valu | trans | 4 | - | 1/是/4 | - | - | - | - |
| `v_readfirstlane` | `v_readfirstlane_b32 s48, v40` | valu | core | 4 | - | 1/是/18 | - | - | - | sgpr_vw |
| `v_sqrt_f32` | `v_sqrt_f32 v128, v40` | valu | trans | 4 | - | 1/是/4 | - | - | - | - |
| `buffer_load_b128` | `buffer_load_dwordx4 v[192:195], v2, s[12:15], null offen offset:0` | vmem | - | 8 | vmcnt | - | [59, 4] | - | - | sgpr_r |
| `buffer_load_b32` | `buffer_load_dword v192, v0, s[12:15], null offen offset:0` | vmem | - | 8 | vmcnt | - | [53, 1] | - | - | sgpr_r |
| `global_atomic_add_u32` | `global_atomic_add_u32 v0, v40, s[8:9] offset:2048` | vmem | - | 8 | vscnt | - | [214, 1] | - | - | sgpr_r,wide |
| `global_load_b128` | `global_load_dwordx4 v[192:195], v2, s[10:11] offset:0` | vmem | - | 8 | vmcnt | - | [59, 4] | - | - | sgpr_r |
| `global_load_b32` | `global_load_dword v192, v0, s[10:11] offset:0` | vmem | - | 8 | vmcnt | - | [53, 1] | - | - | sgpr_r |
| `global_load_b32_s96` | `global_load_dword v192, v0, s[96:97] offset:0` | vmem | - | 8 | vmcnt | - | [53, 1] | - | - | sgpr_r |
| `global_load_b64` | `global_load_dwordx2 v[192:193], v2, s[10:11] offset:0` | vmem | - | 8 | vmcnt | - | [57, 4] | - | - | sgpr_r |
| `global_store_b128` | `global_store_dwordx4 v2, v[40:43], s[8:9] offset:0` | vmem | - | 8 | vscnt | - | [241, 1] | - | - | sgpr_r,wide |
| `global_store_b32` | `global_store_dword v0, v40, s[8:9] offset:0` | vmem | - | 8 | vscnt | - | [215, 5] | - | - | sgpr_r,wide |
| `s_wait_alu_idle` | `s_waitcnt_depctr depctr_va_vdst(0)` | waitalu | - | 4 | - | - | - | - | - | - |

SGPR 列：sgpr_w = 写 SGPR（武装联锁），sgpr_r = 访存读 SGPR（受联锁），sgpr_vw = VALU 写 SGPR，wide = 宽消费者，sgpr_src = VALU 读 SGPR。

## 3. 发射单元规则

- `valu`：VALU：按子类的发射间隔 rate 连发；coexec=True 的子类可落在 WMMA 窗口的 VALU 槽里与 WMMA 并行
- `salu`：SALU：每拍可发，部分慢 SALU 进 salu_slow 队列；写 SGPR 会武装 SGPR 联锁（见第 4 节）
- `smem`：标量访存：受 in-flight 上限约束，读写 SGPR 联锁
- `lds`：LDS：store / 原子类进写队列（S 拍服务一条、最多积压 B），load 不排队；完成延迟见 mem
- `vmem`：向量访存：store / atomic 进写队列；读 SGPR 地址时受 SGPR 联锁
- `tdm`：TDM（tensor DMA）：受 in-flight 上限与 tdm_* 规则约束，读 SGPR 描述符
- `seq`：sequencer 指令（s_nop / s_wait_*cnt / s_barrier_wait）：WMMA 后 ≥ seq_after_w 拍，其他指令后 ≥ seq_after_x 拍，连续两条 ≥ seq_after_seq 拍
- `waitalu`：s_wait_alu：等 VALU / SALU 结果，等待结束后下一条 WMMA ≥ 放行 + wmma_after_wait_alu
- `msb`：s_set_vgpr_msb：通常免费，紧跟访存 / s_wait / WMMA 时有空洞（msb_* 参数）
- `barrier`：s_barrier_signal：独立单元，两次 signal 间隔 ≥ barrier_period
- `other`：未分类

## 4. 模型参数（全部，单位：拍）

| 参数 | 含义 | 值 |
|---|---|---|
| `backedge` | 循环回跳 → 下一轮第一条指令的拍数 | `0` |
| `barrier_period` | 两条 s_barrier_signal（或 s_barrier）的最小间隔 | `0` |
| `dep` | VALU VGPR 依赖：执行拍 = 发射 + lag；消费者在生产者执行 + fwd[子类] 之前读时 lag 增加；lag 超过 backlog（trans 为 backlog_trans，WMMA 为 backlog_w）时停发；s_wait_alu va_vdst(0) 清零 | `{"on": false}` |
| `fetch_cap` | 取指令牌桶容量（字节） | `64` |
| `fetch_on` | （无说明） | `false` |
| `fetch_rate` | 取指令牌桶：每拍补充的字节数 | `16` |
| `inflight` | 在途上限：N = 最多在途条数，release = 槽位释放延迟 | `{}` |
| `issue_queue` | （无说明） | `{"accumulator_delay": 1, "accumulator_reuse": true, "branch_base": 17, "branch_halfline": 1, "branch_split_wmma": 1, "capacity": 8, "enabled": true, "idle_wmma": 1, "independent_salu": true, "ingress": 7, "iterations": 9, "iu4": true, "valu_service": {"v_add_f32": 1}, "valu_to_wmma": 1}` |
| `mem` | 访存完成：[第一条完成延迟, 连续完成的最小间隔] | `{"buffer_load_b128": [59, 4], "buffer_load_b32": [53, 1], "ds_add_u32": [16, 2], "ds_bpermute_b32": [18, 3], "ds_load_2addr_b32": [15, 2], "ds_load_b128": [20, 1], "ds_load_b32": [14, 1], "ds_load_b64": [18, 4], "ds_store_b128": [22, 1], "ds_store_b32": [16, 2], "ds_store_b64": [20, 4], "global_atomic_add_u32": [214, 1], "global_load_b128": [59, 4], "global_load_b32": [53, 1], "global_load_b32_s96": [53, 1], "global_load_b64": [57, 4], "global_store_b128": [241, 1], "global_store_b32": [215, 5], "s_buffer_load_b32": [10, 1], "s_load_b128": [10, 1], "s_load_b32": [10, 1]}` |
| `msb_free_run` | 连续这么多条 MSB 内不占拍 | `0` |
| `msb_hole` | 访存后的下一条非 MSB 指令 ≥ mem + [1 条 MSB, ≥2 条 MSB] | `[0, 0]` |
| `msb_run_extra` | 超出 msb_free_run 后每条额外拍数 | `0` |
| `msb_seq_hole` | s_wait / s_nop 之后 1/2/3 条 MSB 时，下一条 ≥ seq + 值（再多每条 + 2） | `[0]` |
| `msb_w_hole` | WMMA 后跟 ≥ 2 条 MSB 时，下一条 ≥ W + 该值（失去 2/3 号 VALU 槽） | `0` |
| `queues` | 队列：S = 每条服务拍数，B = 最大积压（拍），members = 成员 | `{}` |
| `salu_lat` | SALU 结果被 s_wait_alu 看到的延迟 | `0` |
| `seq_after_seq` | 两条 sequencer 指令的最小间隔 | `0` |
| `seq_after_w` | WMMA 之后的 sequencer 指令最早拍 | `0` |
| `seq_after_x` | 非 WMMA 指令之后的 sequencer 指令最早拍 | `0` |
| `sgpr_chain_occ` | 这些 SALU 连续写 SGPR 时每条额外占用的拍数 | `{}` |
| `sgpr_salu_base` | 按生产者覆盖 sgpr_salu_to_mem | `{}` |
| `sgpr_salu_to_mem` | SALU 写 SGPR → VMEM/SMEM/TDM 读该 SGPR 的最小距离（拍） | `0` |
| `sgpr_salu_to_mem_wide` | 同上，消费者为 global_store* / atomic / tensor_* | `0` |
| `sgpr_salu_to_vw` | SALU → v_readfirstlane / v_cmp 的最小距离 | `0` |
| `sgpr_store_pending_extra` | 有 store / atomic / TDM 在途时，SALU→访存联锁再加的拍数 | `0` |
| `sgpr_valu_to_mem` | VALU（v_readfirstlane / v_cmp→VCC）写 SGPR → 访存读的最小距离 | `0` |
| `sgpr_valu_to_mem_wide` | 同上，宽消费者 | `0` |
| `sgpr_valu_to_salu` | v_readfirstlane → SALU 读的最小距离 | `0` |
| `standalone` | （无说明） | `{"rates": {"s_and_b64": 1, "s_bfe_u32_lit": 1, "s_lshl_b32": 1, "s_mov_b32": 1, "s_mov_b64": 1, "s_mov_s96": 1, "v_add_f32": 1, "v_add_f32_e64": 1, "v_add_f32_sgpr": 1, "v_add_f64": 15, "v_add_nc_u32": 1, "v_cndmask_b32": 1, "v_cvt_f32_f16": 1, "v_dual_add_mul": 1, "v_exp_f32": 4, "v_fma_f32": 1, "v_fma_f64": 15, "v_log_f32": 4, "v_max_f32": 1, "v_mov_b32": 1, "v_mov_b32_lit": 1, "v_mul_f64": 15, "v_mul_lo_u32": 4, "v_perm_b32": 1, "v_pk_fma_f16": 1, "v_rcp_f32": 4, "v_readfirstlane": 1, "v_sqrt_f32": 4}}` |
| `store_read` | store 数据从 VGPR 读口取：每窗口最多 cap 条不冲突，超出时每条偷 steal 拍 | `{"cap": 0, "issue_blocks": 0, "steal": 0}` |
| `tdm_after` | TDM 之后下一条指令的最小间隔 | `0` |
| `tdm_after_stall` | TDM in-flight 满后，下一条 TDM 的额外间隔 | `0` |
| `tdm_block` | TDM 在途数 ≥ pending 时，VMEM 请求按第一条 TDM 完成 − offset 计；ahead_after / behind 为前后修正 | `{"ahead_after": 0, "behind": 0, "offset": 0, "pending": 1}` |
| `trans_to_dp` | trans 之后的 DP VALU 至少隔这么多拍 | `0` |
| `valu` | VALU 子类：rate = 到下一条 VALU 的最小拍数，rate_in_window = 在 WMMA 窗口里的间隔，coexec = 能否与 WMMA 并行（False 则会推迟下一条 WMMA），lat = 结果延迟 | `{"core": {"coexec": true, "lat": 0, "rate": 1}, "dp": {"coexec": true, "lat": 0, "rate": 1}, "quarter": {"coexec": true, "lat": 0, "rate": 1}, "trans": {"coexec": true, "lat": 0, "rate": 1, "rate_in_window": 1}, "vnop": {"coexec": true, "lat": 0, "rate": 1}}` |
| `valu_lat_override` | 个别 VALU 的结果延迟（覆盖子类默认值） | `{"v_add_f32": 16, "v_add_f32_e64": 16, "v_add_f32_sgpr": 16, "v_add_f64": 32, "v_add_nc_u32": 16, "v_cmp_gt_f32": 16, "v_cndmask_b32": 16, "v_cvt_f32_f16": 16, "v_dual_add_mul": 16, "v_exp_f32": 4, "v_fma_f32": 16, "v_fma_f32_lit": 16, "v_fma_f64": 33, "v_log_f32": 4, "v_max_f32": 16, "v_mov_b32": 16, "v_mov_b32_lit": 15, "v_mul_f64": 32, "v_mul_lo_u32": 2, "v_nop": 15, "v_perm_b32": 16, "v_pk_fma_f16": 16, "v_rcp_f32": 4, "v_readfirstlane": 18, "v_sqrt_f32": 4}` |
| `valu_sgpr_src_to_salu` | 读 SGPR 的 VALU → SALU/SMEM 的最小距离 | `0` |
| `vmem_after_store` | store 之后的 VMEM 最小间隔 | `0` |
| `vnop_to_salu` | v_nop → SALU/SMEM 的最小距离 | `0` |
| `wait_alu_after_seq` | 紧跟 s_nop / s_wait_* 的空闲 s_wait_alu 也占一拍 | `0` |
| `wmma_after_wait_alu` | 阻塞型 s_wait_alu 放行后，下一条 WMMA 最早在放行 + 该值（其他指令 + 1） | `0` |

