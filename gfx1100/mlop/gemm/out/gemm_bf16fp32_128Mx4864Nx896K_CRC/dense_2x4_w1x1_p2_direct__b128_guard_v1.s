.amdhsa_code_object_version 6
.text
.globl dense_2x4_w1x1_p2_direct__b128_guard_v1
.type dense_2x4_w1x1_p2_direct__b128_guard_v1,@function
.p2align 8
dense_2x4_w1x1_p2_direct__b128_guard_v1:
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
    s_mov_b32 s50, 2490368
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 8716288
    s_mov_b32 s47, 0x31004000
    s_cmp_lt_u32 s41, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s42, 229376
    s_mov_b32 s43, 0x31004000
    s_mov_b32 s4, 0
    s_mov_b32 s6, 0
    s_mov_b32 s8, 0
    s_cmp_eq_u32 s12, 128
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s13, 4864
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 4864
    s_cbranch_scc0 .Lendpgm
    s_mul_hi_u32 s10, s2, 56512727
    s_mul_i32 s11, s10, 76
    s_sub_u32 s11, s2, s11
    s_cmp_ge_u32 s11, 76
    s_cselect_b32 s18, 1, 0
    s_add_u32 s10, s10, s18
    s_mul_i32 s11, s10, 76
    s_sub_u32 s11, s2, s11
    s_mul_i32 s10, s10, 32
    s_mul_i32 s11, s11, 64
    v_and_b32 v1, 31, v0
    v_lshrrev_b32 v2, 5, v0
    v_lshrrev_b32 v3, 0, v2
    v_and_b32 v4, 0, v2
    v_lshl_add_u32 v3, v3, 5, s10
    v_lshl_add_u32 v4, v4, 6, s11
    v_and_b32 v5, 15, v1
    v_lshrrev_b32 v6, 1, v5
    v_and_b32 v13, 1, v5
    v_lshl_add_u32 v6, v13, 3, v6
    v_add_nc_u32 v7, v5, v3
    v_add_nc_u32 v8, v6, v4
    v_add_nc_u32 v16, 0, v7
    v_mul_lo_u32 v16, 1792, v16
    v_add_nc_u32 v17, 16, v7
    v_mul_lo_u32 v17, 1792, v17
    v_add_nc_u32 v18, 0, v8
    v_mul_lo_u32 v18, 1792, v18
    v_add_nc_u32 v19, 16, v8
    v_mul_lo_u32 v19, 1792, v19
    v_add_nc_u32 v20, 32, v8
    v_mul_lo_u32 v20, 1792, v20
    v_add_nc_u32 v21, 48, v8
    v_mul_lo_u32 v21, 1792, v21
    v_lshrrev_b32 v13, 4, v1
    v_lshl_add_u32 v13, v13, 3, v4
    v_mul_lo_u32 v9, 4864, v7
    v_add_nc_u32 v9, v13, v9
    v_lshlrev_b32 v9, 2, v9
    v_alignbit_b32 v14, v16, v16, 4
    v_cmp_gt_u32_e64 s34, v14, 14224
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v17, v17, 4
    v_cmp_gt_u32_e64 s34, v14, 14224
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v18, v18, 4
    v_cmp_gt_u32_e64 s34, v14, 544656
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v19, v19, 4
    v_cmp_gt_u32_e64 s34, v14, 544656
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v20, v20, 4
    v_cmp_gt_u32_e64 s34, v14, 544656
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v21, v21, 4
    v_cmp_gt_u32_e64 s34, v14, 544656
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_load_b128 v[86:89], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[90:93], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[94:97], v17, s[40:43], s4 offen offset:0
    buffer_load_b128 v[98:101], v17, s[40:43], s4 offen offset:16
    buffer_load_b128 v[102:105], v18, s[44:47], s6 offen offset:0
    buffer_load_b128 v[106:109], v18, s[44:47], s6 offen offset:16
    buffer_load_b128 v[110:113], v19, s[44:47], s6 offen offset:0
    buffer_load_b128 v[114:117], v19, s[44:47], s6 offen offset:16
    buffer_load_b128 v[118:121], v20, s[44:47], s6 offen offset:0
    buffer_load_b128 v[122:125], v20, s[44:47], s6 offen offset:16
    buffer_load_b128 v[126:129], v21, s[44:47], s6 offen offset:0
    buffer_load_b128 v[130:133], v21, s[44:47], s6 offen offset:16
    v_mov_b32 v22, 0
    v_mov_b32 v23, 0
    v_mov_b32 v24, 0
    v_mov_b32 v25, 0
    v_mov_b32 v26, 0
    v_mov_b32 v27, 0
    v_mov_b32 v28, 0
    v_mov_b32 v29, 0
    v_mov_b32 v30, 0
    v_mov_b32 v31, 0
    v_mov_b32 v32, 0
    v_mov_b32 v33, 0
    v_mov_b32 v34, 0
    v_mov_b32 v35, 0
    v_mov_b32 v36, 0
    v_mov_b32 v37, 0
    v_mov_b32 v38, 0
    v_mov_b32 v39, 0
    v_mov_b32 v40, 0
    v_mov_b32 v41, 0
    v_mov_b32 v42, 0
    v_mov_b32 v43, 0
    v_mov_b32 v44, 0
    v_mov_b32 v45, 0
    v_mov_b32 v46, 0
    v_mov_b32 v47, 0
    v_mov_b32 v48, 0
    v_mov_b32 v49, 0
    v_mov_b32 v50, 0
    v_mov_b32 v51, 0
    v_mov_b32 v52, 0
    v_mov_b32 v53, 0
    v_mov_b32 v54, 0
    v_mov_b32 v55, 0
    v_mov_b32 v56, 0
    v_mov_b32 v57, 0
    v_mov_b32 v58, 0
    v_mov_b32 v59, 0
    v_mov_b32 v60, 0
    v_mov_b32 v61, 0
    v_mov_b32 v62, 0
    v_mov_b32 v63, 0
    v_mov_b32 v64, 0
    v_mov_b32 v65, 0
    v_mov_b32 v66, 0
    v_mov_b32 v67, 0
    v_mov_b32 v68, 0
    v_mov_b32 v69, 0
    v_mov_b32 v70, 0
    v_mov_b32 v71, 0
    v_mov_b32 v72, 0
    v_mov_b32 v73, 0
    v_mov_b32 v74, 0
    v_mov_b32 v75, 0
    v_mov_b32 v76, 0
    v_mov_b32 v77, 0
    v_mov_b32 v78, 0
    v_mov_b32 v79, 0
    v_mov_b32 v80, 0
    v_mov_b32 v81, 0
    v_mov_b32 v82, 0
    v_mov_b32 v83, 0
    v_mov_b32 v84, 0
    v_mov_b32 v85, 0
    s_mov_b32 s20, 28
.Lcore:
    s_add_u32 s4, s4, 32
    s_add_u32 s6, s6, 32
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[134:137], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[138:141], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[142:145], v17, s[40:43], s4 offen offset:0
    buffer_load_b128 v[146:149], v17, s[40:43], s4 offen offset:16
    buffer_load_b128 v[150:153], v18, s[44:47], s6 offen offset:0
    buffer_load_b128 v[154:157], v18, s[44:47], s6 offen offset:16
    buffer_load_b128 v[158:161], v19, s[44:47], s6 offen offset:0
    buffer_load_b128 v[162:165], v19, s[44:47], s6 offen offset:16
    buffer_load_b128 v[166:169], v20, s[44:47], s6 offen offset:0
    buffer_load_b128 v[170:173], v20, s[44:47], s6 offen offset:16
    buffer_load_b128 v[174:177], v21, s[44:47], s6 offen offset:0
    buffer_load_b128 v[178:181], v21, s[44:47], s6 offen offset:16
    s_waitcnt vmcnt(18)
    v_wmma_f32_16x16x16_bf16 v[22:29], v[102:109], v[86:93], v[22:29]
    v_wmma_f32_16x16x16_bf16 v[54:61], v[102:109], v[94:101], v[54:61]
    s_waitcnt vmcnt(16)
    v_wmma_f32_16x16x16_bf16 v[30:37], v[110:117], v[86:93], v[30:37]
    v_wmma_f32_16x16x16_bf16 v[62:69], v[110:117], v[94:101], v[62:69]
    s_waitcnt vmcnt(14)
    v_wmma_f32_16x16x16_bf16 v[38:45], v[118:125], v[86:93], v[38:45]
    v_wmma_f32_16x16x16_bf16 v[70:77], v[118:125], v[94:101], v[70:77]
    s_waitcnt vmcnt(12)
    v_wmma_f32_16x16x16_bf16 v[46:53], v[126:133], v[86:93], v[46:53]
    v_wmma_f32_16x16x16_bf16 v[78:85], v[126:133], v[94:101], v[78:85]
    s_sub_u32 s20, s20, 1
    s_cmp_eq_u32 s20, 0
    s_cbranch_scc1 .Ldrain
    s_add_u32 s4, s4, 32
    s_add_u32 s6, s6, 32
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[86:89], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[90:93], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[94:97], v17, s[40:43], s4 offen offset:0
    buffer_load_b128 v[98:101], v17, s[40:43], s4 offen offset:16
    buffer_load_b128 v[102:105], v18, s[44:47], s6 offen offset:0
    buffer_load_b128 v[106:109], v18, s[44:47], s6 offen offset:16
    buffer_load_b128 v[110:113], v19, s[44:47], s6 offen offset:0
    buffer_load_b128 v[114:117], v19, s[44:47], s6 offen offset:16
    buffer_load_b128 v[118:121], v20, s[44:47], s6 offen offset:0
    buffer_load_b128 v[122:125], v20, s[44:47], s6 offen offset:16
    buffer_load_b128 v[126:129], v21, s[44:47], s6 offen offset:0
    buffer_load_b128 v[130:133], v21, s[44:47], s6 offen offset:16
    s_waitcnt vmcnt(18)
    v_wmma_f32_16x16x16_bf16 v[22:29], v[150:157], v[134:141], v[22:29]
    v_wmma_f32_16x16x16_bf16 v[54:61], v[150:157], v[142:149], v[54:61]
    s_waitcnt vmcnt(16)
    v_wmma_f32_16x16x16_bf16 v[30:37], v[158:165], v[134:141], v[30:37]
    v_wmma_f32_16x16x16_bf16 v[62:69], v[158:165], v[142:149], v[62:69]
    s_waitcnt vmcnt(14)
    v_wmma_f32_16x16x16_bf16 v[38:45], v[166:173], v[134:141], v[38:45]
    v_wmma_f32_16x16x16_bf16 v[70:77], v[166:173], v[142:149], v[70:77]
    s_waitcnt vmcnt(12)
    v_wmma_f32_16x16x16_bf16 v[46:53], v[174:181], v[134:141], v[46:53]
    v_wmma_f32_16x16x16_bf16 v[78:85], v[174:181], v[142:149], v[78:85]
    s_branch .Lcore
.Ldrain:
    s_waitcnt vmcnt(6)
    v_wmma_f32_16x16x16_bf16 v[22:29], v[150:157], v[134:141], v[22:29]
    v_wmma_f32_16x16x16_bf16 v[54:61], v[150:157], v[142:149], v[54:61]
    s_waitcnt vmcnt(4)
    v_wmma_f32_16x16x16_bf16 v[30:37], v[158:165], v[134:141], v[30:37]
    v_wmma_f32_16x16x16_bf16 v[62:69], v[158:165], v[142:149], v[62:69]
    s_waitcnt vmcnt(2)
    v_wmma_f32_16x16x16_bf16 v[38:45], v[166:173], v[134:141], v[38:45]
    v_wmma_f32_16x16x16_bf16 v[70:77], v[166:173], v[142:149], v[70:77]
    s_waitcnt vmcnt(0)
    v_wmma_f32_16x16x16_bf16 v[46:53], v[174:181], v[134:141], v[46:53]
    v_wmma_f32_16x16x16_bf16 v[78:85], v[174:181], v[142:149], v[78:85]
.Lpublish:
    v_add_nc_u32 v13, 0, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155646
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[22:25], v13, s[48:51], s8 offen
    buffer_store_b128 v[26:29], v13, s[48:51], s8 offen offset:16
    v_add_nc_u32 v13, 64, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155646
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[30:33], v13, s[48:51], s8 offen
    buffer_store_b128 v[34:37], v13, s[48:51], s8 offen offset:16
    v_add_nc_u32 v13, 128, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155646
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[38:41], v13, s[48:51], s8 offen
    buffer_store_b128 v[42:45], v13, s[48:51], s8 offen offset:16
    v_add_nc_u32 v13, 192, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155646
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[46:49], v13, s[48:51], s8 offen
    buffer_store_b128 v[50:53], v13, s[48:51], s8 offen offset:16
    v_add_nc_u32 v13, 311296, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155646
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[54:57], v13, s[48:51], s8 offen
    buffer_store_b128 v[58:61], v13, s[48:51], s8 offen offset:16
    v_add_nc_u32 v13, 311360, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155646
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[62:65], v13, s[48:51], s8 offen
    buffer_store_b128 v[66:69], v13, s[48:51], s8 offen offset:16
    v_add_nc_u32 v13, 311424, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155646
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[70:73], v13, s[48:51], s8 offen
    buffer_store_b128 v[74:77], v13, s[48:51], s8 offen offset:16
    v_add_nc_u32 v13, 311488, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155646
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[78:81], v13, s[48:51], s8 offen
    buffer_store_b128 v[82:85], v13, s[48:51], s8 offen offset:16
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
.size dense_2x4_w1x1_p2_direct__b128_guard_v1, .Lend-dense_2x4_w1x1_p2_direct__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel dense_2x4_w1x1_p2_direct__b128_guard_v1
.amdhsa_group_segment_fixed_size 0
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 56
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 182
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
    .name: dense_2x4_w1x1_p2_direct__b128_guard_v1
    .symbol: dense_2x4_w1x1_p2_direct__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 182
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [32, 1, 1]
    .max_flat_workgroup_size: 32
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
