.amdhsa_code_object_version 6
.text
.globl dense_1x1_w1x1_p8_direct__b128_guard_v1
.type dense_1x1_w1x1_p8_direct__b128_guard_v1,@function
.p2align 8
dense_1x1_w1x1_p8_direct__b128_guard_v1:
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
    s_mov_b32 s50, 16384
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 16384
    s_mov_b32 s47, 0x31004000
    s_cmp_lt_u32 s41, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s42, 32768
    s_mov_b32 s43, 0x31004000
    s_mov_b32 s4, 0
    s_mov_b32 s6, 0
    s_mov_b32 s8, 0
    s_cmp_eq_u32 s12, 128
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s13, 64
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 128
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 128
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 64
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 64
    s_cbranch_scc0 .Lendpgm
    s_lshr_b32 s10, s2, 2
    s_and_b32 s11, s2, 3
    s_mul_i32 s10, s10, 16
    s_mul_i32 s11, s11, 16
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
    v_mul_lo_u32 v16, 256, v16
    v_lshrrev_b32 v10, 1, v1
    v_mul_lo_u32 v10, 512, v10
    v_and_b32 v13, 1, v1
    v_lshl_add_u32 v10, v13, 3, v10
    v_add_nc_u32 v10, v4, v10
    v_lshlrev_b32 v10, 1, v10
    v_lshlrev_b32 v12, 12, v2
    v_lshl_add_u32 v11, v1, 7, v12
    v_lshl_add_u32 v12, v6, 4, v12
    s_mov_b32 s21, 0x05040100
    s_mov_b32 s22, 0x07060302
    v_lshrrev_b32 v13, 4, v1
    v_lshl_add_u32 v13, v13, 3, v4
    v_mul_lo_u32 v9, 64, v7
    v_add_nc_u32 v9, v13, v9
    v_lshlrev_b32 v9, 1, v9
    v_alignbit_b32 v14, v16, v16, 4
    v_cmp_gt_u32_e64 s34, v14, 2032
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v10, v10, 4
    v_cmp_gt_u32_e64 s34, v14, 967
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_load_b128 v[154:157], v10, s[44:47], s6 offen offset:0
    buffer_load_b128 v[158:161], v10, s[44:47], s6 offen offset:128
    buffer_load_b128 v[162:165], v10, s[44:47], s6 offen offset:256
    buffer_load_b128 v[166:169], v10, s[44:47], s6 offen offset:384
    buffer_load_b128 v[170:173], v10, s[44:47], s6 offen offset:512
    buffer_load_b128 v[174:177], v10, s[44:47], s6 offen offset:640
    buffer_load_b128 v[178:181], v10, s[44:47], s6 offen offset:768
    buffer_load_b128 v[182:185], v10, s[44:47], s6 offen offset:896
    buffer_load_b128 v[26:29], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[30:33], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[34:37], v16, s[40:43], s4 offen offset:32
    buffer_load_b128 v[38:41], v16, s[40:43], s4 offen offset:48
    buffer_load_b128 v[42:45], v16, s[40:43], s4 offen offset:64
    buffer_load_b128 v[46:49], v16, s[40:43], s4 offen offset:80
    buffer_load_b128 v[50:53], v16, s[40:43], s4 offen offset:96
    buffer_load_b128 v[54:57], v16, s[40:43], s4 offen offset:112
    buffer_load_b128 v[58:61], v16, s[40:43], s4 offen offset:128
    buffer_load_b128 v[62:65], v16, s[40:43], s4 offen offset:144
    buffer_load_b128 v[66:69], v16, s[40:43], s4 offen offset:160
    buffer_load_b128 v[70:73], v16, s[40:43], s4 offen offset:176
    buffer_load_b128 v[74:77], v16, s[40:43], s4 offen offset:192
    buffer_load_b128 v[78:81], v16, s[40:43], s4 offen offset:208
    buffer_load_b128 v[82:85], v16, s[40:43], s4 offen offset:224
    buffer_load_b128 v[86:89], v16, s[40:43], s4 offen offset:240
    v_mov_b32 v18, 0
    v_mov_b32 v19, 0
    v_mov_b32 v20, 0
    v_mov_b32 v21, 0
    v_mov_b32 v22, 0
    v_mov_b32 v23, 0
    v_mov_b32 v24, 0
    v_mov_b32 v25, 0
    s_mov_b32 s20, 1
.Lcore:
    s_waitcnt vmcnt(16)
    v_perm_b32 v90, v158, v154, s21
    v_perm_b32 v91, v166, v162, s21
    v_perm_b32 v92, v174, v170, s21
    v_perm_b32 v93, v182, v178, s21
    v_perm_b32 v94, v158, v154, s22
    v_perm_b32 v95, v166, v162, s22
    v_perm_b32 v96, v174, v170, s22
    v_perm_b32 v97, v182, v178, s22
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_store_b128 v11, v[90:93] offset:0
    ds_store_b128 v11, v[94:97] offset:16
    v_perm_b32 v90, v159, v155, s21
    v_perm_b32 v91, v167, v163, s21
    v_perm_b32 v92, v175, v171, s21
    v_perm_b32 v93, v183, v179, s21
    v_perm_b32 v94, v159, v155, s22
    v_perm_b32 v95, v167, v163, s22
    v_perm_b32 v96, v175, v171, s22
    v_perm_b32 v97, v183, v179, s22
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_store_b128 v11, v[90:93] offset:32
    ds_store_b128 v11, v[94:97] offset:48
    v_perm_b32 v90, v160, v156, s21
    v_perm_b32 v91, v168, v164, s21
    v_perm_b32 v92, v176, v172, s21
    v_perm_b32 v93, v184, v180, s21
    v_perm_b32 v94, v160, v156, s22
    v_perm_b32 v95, v168, v164, s22
    v_perm_b32 v96, v176, v172, s22
    v_perm_b32 v97, v184, v180, s22
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_store_b128 v11, v[90:93] offset:64
    ds_store_b128 v11, v[94:97] offset:80
    v_perm_b32 v90, v161, v157, s21
    v_perm_b32 v91, v169, v165, s21
    v_perm_b32 v92, v177, v173, s21
    v_perm_b32 v93, v185, v181, s21
    v_perm_b32 v94, v161, v157, s22
    v_perm_b32 v95, v169, v165, s22
    v_perm_b32 v96, v177, v173, s22
    v_perm_b32 v97, v185, v181, s22
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_store_b128 v11, v[90:93] offset:96
    ds_store_b128 v11, v[94:97] offset:112
    s_waitcnt lgkmcnt(0)
    ds_load_b128 v[90:93], v12 offset:0
    ds_load_b128 v[94:97], v12 offset:256
    ds_load_b128 v[98:101], v12 offset:512
    ds_load_b128 v[102:105], v12 offset:768
    ds_load_b128 v[106:109], v12 offset:1024
    ds_load_b128 v[110:113], v12 offset:1280
    ds_load_b128 v[114:117], v12 offset:1536
    ds_load_b128 v[118:121], v12 offset:1792
    ds_load_b128 v[122:125], v12 offset:2048
    ds_load_b128 v[126:129], v12 offset:2304
    ds_load_b128 v[130:133], v12 offset:2560
    ds_load_b128 v[134:137], v12 offset:2816
    ds_load_b128 v[138:141], v12 offset:3072
    ds_load_b128 v[142:145], v12 offset:3328
    ds_load_b128 v[146:149], v12 offset:3584
    ds_load_b128 v[150:153], v12 offset:3840
    s_waitcnt vmcnt(14)
    s_waitcnt lgkmcnt(14)
    v_wmma_f32_16x16x16_bf16 v[18:25], v[90:97], v[26:33], v[18:25]
    s_waitcnt vmcnt(12)
    s_waitcnt lgkmcnt(12)
    v_wmma_f32_16x16x16_bf16 v[18:25], v[98:105], v[34:41], v[18:25]
    s_waitcnt vmcnt(10)
    s_waitcnt lgkmcnt(10)
    v_wmma_f32_16x16x16_bf16 v[18:25], v[106:113], v[42:49], v[18:25]
    s_waitcnt vmcnt(8)
    s_waitcnt lgkmcnt(8)
    v_wmma_f32_16x16x16_bf16 v[18:25], v[114:121], v[50:57], v[18:25]
    s_waitcnt vmcnt(6)
    s_waitcnt lgkmcnt(6)
    v_wmma_f32_16x16x16_bf16 v[18:25], v[122:129], v[58:65], v[18:25]
    s_waitcnt vmcnt(4)
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_bf16 v[18:25], v[130:137], v[66:73], v[18:25]
    s_waitcnt vmcnt(2)
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_bf16 v[18:25], v[138:145], v[74:81], v[18:25]
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_bf16 v[18:25], v[146:153], v[82:89], v[18:25]
.Lpublish:
    v_bfe_u32 v14, v18, 16, 1
    v_add3_u32 v14, v18, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v18, v18
    v_cndmask_b32_e64 v18, v14, 0x7fc00000, s23
    v_lshrrev_b32 v18, 16, v18
    v_bfe_u32 v14, v19, 16, 1
    v_add3_u32 v14, v19, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v19, v19
    v_cndmask_b32_e64 v19, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v20, 16, 1
    v_add3_u32 v14, v20, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v20, v20
    v_cndmask_b32_e64 v20, v14, 0x7fc00000, s23
    v_lshrrev_b32 v20, 16, v20
    v_bfe_u32 v14, v21, 16, 1
    v_add3_u32 v14, v21, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v21, v21
    v_cndmask_b32_e64 v21, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v22, 16, 1
    v_add3_u32 v14, v22, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v22, v22
    v_cndmask_b32_e64 v22, v14, 0x7fc00000, s23
    v_lshrrev_b32 v22, 16, v22
    v_bfe_u32 v14, v23, 16, 1
    v_add3_u32 v14, v23, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v23, v23
    v_cndmask_b32_e64 v23, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v24, 16, 1
    v_add3_u32 v14, v24, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v24, v24
    v_cndmask_b32_e64 v24, v14, 0x7fc00000, s23
    v_lshrrev_b32 v24, 16, v24
    v_bfe_u32 v14, v25, 16, 1
    v_add3_u32 v14, v25, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v25, v25
    v_cndmask_b32_e64 v25, v14, 0x7fc00000, s23
    v_and_or_b32 v18, v19, 0xffff0000, v18
    v_and_or_b32 v19, v21, 0xffff0000, v20
    v_and_or_b32 v20, v23, 0xffff0000, v22
    v_and_or_b32 v21, v25, 0xffff0000, v24
    v_add_nc_u32 v13, 0, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 1023
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[18:21], v13, s[48:51], s8 offen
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
.size dense_1x1_w1x1_p8_direct__b128_guard_v1, .Lend-dense_1x1_w1x1_p8_direct__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel dense_1x1_w1x1_p8_direct__b128_guard_v1
.amdhsa_group_segment_fixed_size 4096
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 56
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 186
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
    .name: dense_1x1_w1x1_p8_direct__b128_guard_v1
    .symbol: dense_1x1_w1x1_p8_direct__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 4096
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 186
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [32, 1, 1]
    .max_flat_workgroup_size: 32
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
