.amdhsa_code_object_version 6
.text
.globl dense_1x1_w1x1_p8_direct_sk128__b128_guard_v1
.type dense_1x1_w1x1_p8_direct_sk128__b128_guard_v1,@function
.p2align 8
dense_1x1_w1x1_p8_direct_sk128__b128_guard_v1:
    s_setreg_imm32_b32 hwreg(26, 0, 2), 0
    s_load_b64 s[40:41], s[0:1], 0
    s_load_b64 s[44:45], s[0:1], 8
    s_load_b64 s[48:49], s[0:1], 16
    s_load_b128 s[12:15], s[0:1], 24
    s_load_b64 s[16:17], s[0:1], 40
    s_load_b64 s[52:53], s[0:1], 48
    s_waitcnt lgkmcnt(0)
    s_cmp_lt_u32 s53, 65536
    s_cbranch_scc0 .Lendpgm
    s_mov_b32 s54, 16
    s_mov_b32 s55, 0x31004000
    s_cmp_lt_u32 s49, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s50, 262144
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 2097152
    s_mov_b32 s47, 0x31004000
    s_cmp_lt_u32 s41, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s42, 524288
    s_mov_b32 s43, 0x31004000
    s_mov_b32 s4, 0
    s_mov_b32 s6, 0
    s_mov_b32 s8, 0
    s_cmp_eq_u32 s12, 128
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s13, 512
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 512
    s_cbranch_scc0 .Lendpgm
    s_lshr_b32 s10, s2, 5
    s_and_b32 s11, s2, 31
    s_mul_i32 s10, s10, 16
    s_mul_i32 s11, s11, 16
    s_lshr_b32 s4, s11, 4
    s_mul_i32 s4, s4, 256
    s_and_b32 s4, s4, 4095
    s_mov_b32 s6, s4
    v_and_b32 v1, 31, v0
    v_lshrrev_b32 v2, 5, v0
    v_lshrrev_b32 v3, 0, v2
    v_and_b32 v4, 0, v2
    v_lshl_add_u32 v3, v3, 4, s10
    v_lshl_add_u32 v4, v4, 4, s11
    v_and_b32 v5, 15, v1
    v_lshrrev_b32 v6, 1, v5
    v_and_b32 v13, 1, v5
    v_lshl_add_u32 v6, v13, 3, v6
    v_add_nc_u32 v7, v5, v3
    v_add_nc_u32 v8, v6, v4
    v_add_nc_u32 v16, 0, v7
    v_mul_lo_u32 v16, 4096, v16
    v_add_nc_u32 v17, 0, v8
    v_mul_lo_u32 v17, 4096, v17
    v_lshrrev_b32 v13, 4, v1
    v_lshl_add_u32 v13, v13, 3, v4
    v_mul_lo_u32 v9, 512, v7
    v_add_nc_u32 v9, v13, v9
    v_lshlrev_b32 v9, 2, v9
    v_alignbit_b32 v14, v16, v16, 4
    v_cmp_gt_u32_e64 s34, v14, 32512
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v17, v17, 4
    v_cmp_gt_u32_e64 s34, v14, 130816
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_load_b128 v[34:37], v17, s[44:47], s6 offen offset:0
    buffer_load_b128 v[38:41], v17, s[44:47], s6 offen offset:16
    buffer_load_b128 v[26:29], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[30:33], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[50:53], v17, s[44:47], s6 offen offset:32
    buffer_load_b128 v[54:57], v17, s[44:47], s6 offen offset:48
    buffer_load_b128 v[42:45], v16, s[40:43], s4 offen offset:32
    buffer_load_b128 v[46:49], v16, s[40:43], s4 offen offset:48
    buffer_load_b128 v[66:69], v17, s[44:47], s6 offen offset:64
    buffer_load_b128 v[70:73], v17, s[44:47], s6 offen offset:80
    buffer_load_b128 v[58:61], v16, s[40:43], s4 offen offset:64
    buffer_load_b128 v[62:65], v16, s[40:43], s4 offen offset:80
    buffer_load_b128 v[82:85], v17, s[44:47], s6 offen offset:96
    buffer_load_b128 v[86:89], v17, s[44:47], s6 offen offset:112
    buffer_load_b128 v[74:77], v16, s[40:43], s4 offen offset:96
    buffer_load_b128 v[78:81], v16, s[40:43], s4 offen offset:112
    buffer_load_b128 v[98:101], v17, s[44:47], s6 offen offset:128
    buffer_load_b128 v[102:105], v17, s[44:47], s6 offen offset:144
    buffer_load_b128 v[90:93], v16, s[40:43], s4 offen offset:128
    buffer_load_b128 v[94:97], v16, s[40:43], s4 offen offset:144
    buffer_load_b128 v[114:117], v17, s[44:47], s6 offen offset:160
    buffer_load_b128 v[118:121], v17, s[44:47], s6 offen offset:176
    buffer_load_b128 v[106:109], v16, s[40:43], s4 offen offset:160
    buffer_load_b128 v[110:113], v16, s[40:43], s4 offen offset:176
    buffer_load_b128 v[130:133], v17, s[44:47], s6 offen offset:192
    buffer_load_b128 v[134:137], v17, s[44:47], s6 offen offset:208
    buffer_load_b128 v[122:125], v16, s[40:43], s4 offen offset:192
    buffer_load_b128 v[126:129], v16, s[40:43], s4 offen offset:208
    buffer_load_b128 v[146:149], v17, s[44:47], s6 offen offset:224
    buffer_load_b128 v[150:153], v17, s[44:47], s6 offen offset:240
    buffer_load_b128 v[138:141], v16, s[40:43], s4 offen offset:224
    buffer_load_b128 v[142:145], v16, s[40:43], s4 offen offset:240
    v_mov_b32 v18, 0
    v_mov_b32 v19, 0
    v_mov_b32 v20, 0
    v_mov_b32 v21, 0
    v_mov_b32 v22, 0
    v_mov_b32 v23, 0
    v_mov_b32 v24, 0
    v_mov_b32 v25, 0
    s_mov_b32 s20, 16
.Lcore:
    s_sub_u32 s20, s20, 1
    s_cmp_eq_u32 s20, 0
    s_cbranch_scc1 .Ldrain
    s_add_u32 s4, s4, 256
    s_and_b32 s4, s4, 4095
    s_add_u32 s6, s6, 256
    s_and_b32 s6, s6, 4095
    s_waitcnt vmcnt(28)
    v_wmma_f32_16x16x16_f16 v[18:25], v[34:41], v[26:33], v[18:25]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[34:37], v17, s[44:47], s6 offen offset:0
    buffer_load_b128 v[38:41], v17, s[44:47], s6 offen offset:16
    buffer_load_b128 v[26:29], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[30:33], v16, s[40:43], s4 offen offset:16
    s_waitcnt vmcnt(28)
    v_wmma_f32_16x16x16_f16 v[18:25], v[50:57], v[42:49], v[18:25]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[50:53], v17, s[44:47], s6 offen offset:32
    buffer_load_b128 v[54:57], v17, s[44:47], s6 offen offset:48
    buffer_load_b128 v[42:45], v16, s[40:43], s4 offen offset:32
    buffer_load_b128 v[46:49], v16, s[40:43], s4 offen offset:48
    s_waitcnt vmcnt(28)
    v_wmma_f32_16x16x16_f16 v[18:25], v[66:73], v[58:65], v[18:25]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[66:69], v17, s[44:47], s6 offen offset:64
    buffer_load_b128 v[70:73], v17, s[44:47], s6 offen offset:80
    buffer_load_b128 v[58:61], v16, s[40:43], s4 offen offset:64
    buffer_load_b128 v[62:65], v16, s[40:43], s4 offen offset:80
    s_waitcnt vmcnt(28)
    v_wmma_f32_16x16x16_f16 v[18:25], v[82:89], v[74:81], v[18:25]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[82:85], v17, s[44:47], s6 offen offset:96
    buffer_load_b128 v[86:89], v17, s[44:47], s6 offen offset:112
    buffer_load_b128 v[74:77], v16, s[40:43], s4 offen offset:96
    buffer_load_b128 v[78:81], v16, s[40:43], s4 offen offset:112
    s_waitcnt vmcnt(28)
    v_wmma_f32_16x16x16_f16 v[18:25], v[98:105], v[90:97], v[18:25]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[98:101], v17, s[44:47], s6 offen offset:128
    buffer_load_b128 v[102:105], v17, s[44:47], s6 offen offset:144
    buffer_load_b128 v[90:93], v16, s[40:43], s4 offen offset:128
    buffer_load_b128 v[94:97], v16, s[40:43], s4 offen offset:144
    s_waitcnt vmcnt(28)
    v_wmma_f32_16x16x16_f16 v[18:25], v[114:121], v[106:113], v[18:25]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[114:117], v17, s[44:47], s6 offen offset:160
    buffer_load_b128 v[118:121], v17, s[44:47], s6 offen offset:176
    buffer_load_b128 v[106:109], v16, s[40:43], s4 offen offset:160
    buffer_load_b128 v[110:113], v16, s[40:43], s4 offen offset:176
    s_waitcnt vmcnt(28)
    v_wmma_f32_16x16x16_f16 v[18:25], v[130:137], v[122:129], v[18:25]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[130:133], v17, s[44:47], s6 offen offset:192
    buffer_load_b128 v[134:137], v17, s[44:47], s6 offen offset:208
    buffer_load_b128 v[122:125], v16, s[40:43], s4 offen offset:192
    buffer_load_b128 v[126:129], v16, s[40:43], s4 offen offset:208
    s_waitcnt vmcnt(28)
    v_wmma_f32_16x16x16_f16 v[18:25], v[146:153], v[138:145], v[18:25]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[146:149], v17, s[44:47], s6 offen offset:224
    buffer_load_b128 v[150:153], v17, s[44:47], s6 offen offset:240
    buffer_load_b128 v[138:141], v16, s[40:43], s4 offen offset:224
    buffer_load_b128 v[142:145], v16, s[40:43], s4 offen offset:240
    s_branch .Lcore
.Ldrain:
    s_waitcnt vmcnt(28)
    v_wmma_f32_16x16x16_f16 v[18:25], v[34:41], v[26:33], v[18:25]
    s_waitcnt vmcnt(24)
    v_wmma_f32_16x16x16_f16 v[18:25], v[50:57], v[42:49], v[18:25]
    s_waitcnt vmcnt(20)
    v_wmma_f32_16x16x16_f16 v[18:25], v[66:73], v[58:65], v[18:25]
    s_waitcnt vmcnt(16)
    v_wmma_f32_16x16x16_f16 v[18:25], v[82:89], v[74:81], v[18:25]
    s_waitcnt vmcnt(12)
    v_wmma_f32_16x16x16_f16 v[18:25], v[98:105], v[90:97], v[18:25]
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_f16 v[18:25], v[114:121], v[106:113], v[18:25]
    s_waitcnt vmcnt(4)
    v_wmma_f32_16x16x16_f16 v[18:25], v[130:137], v[122:129], v[18:25]
    s_waitcnt vmcnt(0)
    v_wmma_f32_16x16x16_f16 v[18:25], v[146:153], v[138:145], v[18:25]
.Lpublish:
    v_add_nc_u32 v13, 0, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 16382
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[18:21], v13, s[48:51], s8 offen
    buffer_store_b128 v[22:25], v13, s[48:51], s8 offen offset:16
    s_waitcnt_vscnt null, 0
    s_getreg_b32 s34, hwreg(HW_REG_TRAPSTS, 15, 1)
    s_cmp_eq_u32 s34, 0
    s_cbranch_scc1 .Lendpgm
.Lbad_address:
    s_waitcnt vmcnt(0) lgkmcnt(0)
    s_waitcnt_vscnt null, 0
    s_waitcnt_depctr depctr_va_vdst(0)
    s_mov_b32 exec_lo, 1
    v_mov_b32 v0, 0
    v_mov_b32 v1, -1
    v_mov_b32 v2, -1
    v_mov_b32 v3, -1
    v_mov_b32 v4, -1
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_store_b128 v[1:4], v0, s[52:55], 0 offen
    s_waitcnt_vscnt null, 0
.Lendpgm:
    s_endpgm
.Lend:
.size dense_1x1_w1x1_p8_direct_sk128__b128_guard_v1, .Lend-dense_1x1_w1x1_p8_direct_sk128__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel dense_1x1_w1x1_p8_direct_sk128__b128_guard_v1
.amdhsa_group_segment_fixed_size 0
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 56
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 154
.amdhsa_next_free_sgpr 56
.amdhsa_reserve_vcc 0
.amdhsa_float_denorm_mode_16_64 3
.amdhsa_float_denorm_mode_32 3
.end_amdhsa_kernel
.amdgpu_metadata
---
amdhsa.version: [1, 2]
amdhsa.target: amdgcn-amd-amdhsa--gfx1100
amdhsa.kernels:
  - .args:
      - {.value_kind: global_buffer, .offset: 0,  .size: 8, .address_space: global}
      - {.value_kind: global_buffer, .offset: 8,  .size: 8, .address_space: global}
      - {.value_kind: global_buffer, .offset: 16, .size: 8, .address_space: global}
      - {.value_kind: by_value, .offset: 24, .size: 4}
      - {.value_kind: by_value, .offset: 28, .size: 4}
      - {.value_kind: by_value, .offset: 32, .size: 4}
      - {.value_kind: by_value, .offset: 36, .size: 4}
      - {.value_kind: by_value, .offset: 40, .size: 4}
      - {.value_kind: by_value, .offset: 44, .size: 4}
      - {.name: b128_guard_v1, .value_kind: global_buffer, .offset: 48, .size: 8, .address_space: global}
    .name: dense_1x1_w1x1_p8_direct_sk128__b128_guard_v1
    .symbol: dense_1x1_w1x1_p8_direct_sk128__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 154
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [32, 1, 1]
    .max_flat_workgroup_size: 32
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
