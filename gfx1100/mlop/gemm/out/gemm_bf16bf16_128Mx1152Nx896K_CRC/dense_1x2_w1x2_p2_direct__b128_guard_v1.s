.amdhsa_code_object_version 6
.text
.globl dense_1x2_w1x2_p2_direct__b128_guard_v1
.type dense_1x2_w1x2_p2_direct__b128_guard_v1,@function
.p2align 8
dense_1x2_w1x2_p2_direct__b128_guard_v1:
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
    s_mov_b32 s50, 294912
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 2064384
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
    s_cmp_eq_u32 s13, 1152
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 1152
    s_cbranch_scc0 .Lendpgm
    s_mul_hi_u32 s10, s2, 238609294
    s_mul_i32 s11, s10, 18
    s_sub_u32 s11, s2, s11
    s_cmp_ge_u32 s11, 18
    s_cselect_b32 s18, 1, 0
    s_add_u32 s10, s10, s18
    s_mul_i32 s11, s10, 18
    s_sub_u32 s11, s2, s11
    s_mul_i32 s10, s10, 16
    s_mul_i32 s11, s11, 64
    v_and_b32 v1, 31, v0
    v_lshrrev_b32 v2, 5, v0
    v_lshrrev_b32 v3, 1, v2
    v_and_b32 v4, 1, v2
    v_lshl_add_u32 v3, v3, 4, s10
    v_lshl_add_u32 v4, v4, 5, s11
    v_and_b32 v5, 15, v1
    v_lshrrev_b32 v6, 1, v5
    v_and_b32 v13, 1, v5
    v_lshl_add_u32 v6, v13, 3, v6
    v_add_nc_u32 v7, v5, v3
    v_add_nc_u32 v8, v6, v4
    v_add_nc_u32 v16, 0, v7
    v_mul_lo_u32 v16, 1792, v16
    v_add_nc_u32 v17, 0, v8
    v_mul_lo_u32 v17, 1792, v17
    v_add_nc_u32 v18, 16, v8
    v_mul_lo_u32 v18, 1792, v18
    v_lshrrev_b32 v13, 4, v1
    v_lshl_add_u32 v13, v13, 3, v4
    v_mul_lo_u32 v9, 1152, v7
    v_add_nc_u32 v9, v13, v9
    v_lshlrev_b32 v9, 1, v9
    v_alignbit_b32 v14, v16, v16, 4
    v_cmp_gt_u32_e64 s34, v14, 14224
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v17, v17, 4
    v_cmp_gt_u32_e64 s34, v14, 128912
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v18, v18, 4
    v_cmp_gt_u32_e64 s34, v14, 128912
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_load_b128 v[35:38], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[39:42], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[43:46], v17, s[44:47], s6 offen offset:0
    buffer_load_b128 v[47:50], v17, s[44:47], s6 offen offset:16
    buffer_load_b128 v[51:54], v18, s[44:47], s6 offen offset:0
    buffer_load_b128 v[55:58], v18, s[44:47], s6 offen offset:16
    v_mov_b32 v19, 0
    v_mov_b32 v20, 0
    v_mov_b32 v21, 0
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
    s_mov_b32 s20, 28
.Lcore:
    s_add_u32 s4, s4, 32
    s_add_u32 s6, s6, 32
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[59:62], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[63:66], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[67:70], v17, s[44:47], s6 offen offset:0
    buffer_load_b128 v[71:74], v17, s[44:47], s6 offen offset:16
    buffer_load_b128 v[75:78], v18, s[44:47], s6 offen offset:0
    buffer_load_b128 v[79:82], v18, s[44:47], s6 offen offset:16
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_bf16 v[19:26], v[43:50], v[35:42], v[19:26]
    s_waitcnt vmcnt(6)
    v_wmma_f32_16x16x16_bf16 v[27:34], v[51:58], v[35:42], v[27:34]
    s_sub_u32 s20, s20, 1
    s_cmp_eq_u32 s20, 0
    s_cbranch_scc1 .Ldrain
    s_add_u32 s4, s4, 32
    s_add_u32 s6, s6, 32
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[35:38], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[39:42], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[43:46], v17, s[44:47], s6 offen offset:0
    buffer_load_b128 v[47:50], v17, s[44:47], s6 offen offset:16
    buffer_load_b128 v[51:54], v18, s[44:47], s6 offen offset:0
    buffer_load_b128 v[55:58], v18, s[44:47], s6 offen offset:16
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_bf16 v[19:26], v[67:74], v[59:66], v[19:26]
    s_waitcnt vmcnt(6)
    v_wmma_f32_16x16x16_bf16 v[27:34], v[75:82], v[59:66], v[27:34]
    s_branch .Lcore
.Ldrain:
    s_waitcnt vmcnt(2)
    v_wmma_f32_16x16x16_bf16 v[19:26], v[67:74], v[59:66], v[19:26]
    s_waitcnt vmcnt(0)
    v_wmma_f32_16x16x16_bf16 v[27:34], v[75:82], v[59:66], v[27:34]
.Lpublish:
    v_bfe_u32 v14, v19, 16, 1
    v_add3_u32 v14, v19, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v19, v19
    v_cndmask_b32_e64 v19, v14, 0x7fc00000, s23
    v_lshrrev_b32 v19, 16, v19
    v_bfe_u32 v14, v20, 16, 1
    v_add3_u32 v14, v20, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v20, v20
    v_cndmask_b32_e64 v20, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v21, 16, 1
    v_add3_u32 v14, v21, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v21, v21
    v_cndmask_b32_e64 v21, v14, 0x7fc00000, s23
    v_lshrrev_b32 v21, 16, v21
    v_bfe_u32 v14, v22, 16, 1
    v_add3_u32 v14, v22, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v22, v22
    v_cndmask_b32_e64 v22, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v23, 16, 1
    v_add3_u32 v14, v23, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v23, v23
    v_cndmask_b32_e64 v23, v14, 0x7fc00000, s23
    v_lshrrev_b32 v23, 16, v23
    v_bfe_u32 v14, v24, 16, 1
    v_add3_u32 v14, v24, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v24, v24
    v_cndmask_b32_e64 v24, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v25, 16, 1
    v_add3_u32 v14, v25, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v25, v25
    v_cndmask_b32_e64 v25, v14, 0x7fc00000, s23
    v_lshrrev_b32 v25, 16, v25
    v_bfe_u32 v14, v26, 16, 1
    v_add3_u32 v14, v26, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v26, v26
    v_cndmask_b32_e64 v26, v14, 0x7fc00000, s23
    v_and_or_b32 v19, v20, 0xffff0000, v19
    v_and_or_b32 v20, v22, 0xffff0000, v21
    v_and_or_b32 v21, v24, 0xffff0000, v23
    v_and_or_b32 v22, v26, 0xffff0000, v25
    v_add_nc_u32 v13, 0, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 18431
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[19:22], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v27, 16, 1
    v_add3_u32 v14, v27, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v27, v27
    v_cndmask_b32_e64 v27, v14, 0x7fc00000, s23
    v_lshrrev_b32 v27, 16, v27
    v_bfe_u32 v14, v28, 16, 1
    v_add3_u32 v14, v28, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v28, v28
    v_cndmask_b32_e64 v28, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v29, 16, 1
    v_add3_u32 v14, v29, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v29, v29
    v_cndmask_b32_e64 v29, v14, 0x7fc00000, s23
    v_lshrrev_b32 v29, 16, v29
    v_bfe_u32 v14, v30, 16, 1
    v_add3_u32 v14, v30, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v30, v30
    v_cndmask_b32_e64 v30, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v31, 16, 1
    v_add3_u32 v14, v31, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v31, v31
    v_cndmask_b32_e64 v31, v14, 0x7fc00000, s23
    v_lshrrev_b32 v31, 16, v31
    v_bfe_u32 v14, v32, 16, 1
    v_add3_u32 v14, v32, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v32, v32
    v_cndmask_b32_e64 v32, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v33, 16, 1
    v_add3_u32 v14, v33, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v33, v33
    v_cndmask_b32_e64 v33, v14, 0x7fc00000, s23
    v_lshrrev_b32 v33, 16, v33
    v_bfe_u32 v14, v34, 16, 1
    v_add3_u32 v14, v34, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v34, v34
    v_cndmask_b32_e64 v34, v14, 0x7fc00000, s23
    v_and_or_b32 v27, v28, 0xffff0000, v27
    v_and_or_b32 v28, v30, 0xffff0000, v29
    v_and_or_b32 v29, v32, 0xffff0000, v31
    v_and_or_b32 v30, v34, 0xffff0000, v33
    v_add_nc_u32 v13, 32, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 18431
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[27:30], v13, s[48:51], s8 offen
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
.size dense_1x2_w1x2_p2_direct__b128_guard_v1, .Lend-dense_1x2_w1x2_p2_direct__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel dense_1x2_w1x2_p2_direct__b128_guard_v1
.amdhsa_group_segment_fixed_size 0
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 56
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 83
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
    .name: dense_1x2_w1x2_p2_direct__b128_guard_v1
    .symbol: dense_1x2_w1x2_p2_direct__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 83
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [64, 1, 1]
    .max_flat_workgroup_size: 64
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
