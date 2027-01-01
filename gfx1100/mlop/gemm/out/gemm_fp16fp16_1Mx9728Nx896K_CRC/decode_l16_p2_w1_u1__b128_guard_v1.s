.amdhsa_code_object_version 6
.text
.globl decode_l16_p2_w1_u1__b128_guard_v1
.type decode_l16_p2_w1_u1__b128_guard_v1,@function
.p2align 8
decode_l16_p2_w1_u1__b128_guard_v1:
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
    s_mov_b32 s50, 19456
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 17432576
    s_mov_b32 s47, 0x31004000
    s_cmp_lt_u32 s41, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s42, 1792
    s_mov_b32 s43, 0x31004000
    s_mov_b32 s4, 0
    s_mov_b32 s6, 0
    s_mov_b32 s8, 0
    s_cmp_eq_u32 s12, 1
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s13, 9728
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 9728
    s_cbranch_scc0 .Lendpgm
    s_mul_i32 s11, s2, 8
    s_mul_i32 s18, s11, 1792
    s_add_u32 s6, s6, s18
    s_lshl_b32 s18, s11, 1
    s_add_u32 s8, s8, s18
    v_and_b32 v1, 15, v0
    v_lshlrev_b32 v1, 4, v1
    v_lshrrev_b32 v2, 4, v0
    v_lshlrev_b32 v2, 2, v2
    v_lshlrev_b32 v10, 1, v2
    v_mul_lo_u32 v2, 1792, v2
    v_add_nc_u32 v2, v1, v2
    v_add_nc_u32 v3, 1792, v2
    v_add_nc_u32 v4, 3584, v2
    v_add_nc_u32 v5, 5376, v2
    s_sub_u32 s36, s13, s11
    s_sub_u32 s35, s36, 1
    s_mul_i32 s35, s35, 112
    s_add_u32 s35, s35, 15
    s_lshr_b32 s36, s36, 3
    s_sub_u32 s36, s36, 1
    v_alignbit_b32 v14, v1, v1, 4
    v_cmp_gt_u32_e64 s34, v14, 15
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v2, v2, 4
    v_cmp_gt_u32_e64 s34, v14, s35
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v3, v3, 4
    v_cmp_gt_u32_e64 s34, v14, s35
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v4, v4, 4
    v_cmp_gt_u32_e64 s34, v14, s35
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v5, v5, 4
    v_cmp_gt_u32_e64 s34, v14, s35
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_load_b128 v[24:27], v1, s[40:43], s4 offen offset:0
    buffer_load_b128 v[28:31], v2, s[44:47], s6 offen offset:0
    buffer_load_b128 v[32:35], v3, s[44:47], s6 offen offset:0
    buffer_load_b128 v[36:39], v4, s[44:47], s6 offen offset:0
    buffer_load_b128 v[40:43], v5, s[44:47], s6 offen offset:0
    v_mov_b32 v16, 0
    v_mov_b32 v17, 0
    v_mov_b32 v18, 0
    v_mov_b32 v19, 0
    s_mov_b32 s20, 7
.Lcore:
    s_waitcnt vmcnt(0)
    v_dot2_f32_f16 v16, v24, v28, v16
    v_dot2_f32_f16 v17, v24, v32, v17
    v_dot2_f32_f16 v18, v24, v36, v18
    v_dot2_f32_f16 v19, v24, v40, v19
    v_dot2_f32_f16 v16, v25, v29, v16
    v_dot2_f32_f16 v17, v25, v33, v17
    v_dot2_f32_f16 v18, v25, v37, v18
    v_dot2_f32_f16 v19, v25, v41, v19
    v_dot2_f32_f16 v16, v26, v30, v16
    v_dot2_f32_f16 v17, v26, v34, v17
    v_dot2_f32_f16 v18, v26, v38, v18
    v_dot2_f32_f16 v19, v26, v42, v19
    v_dot2_f32_f16 v16, v27, v31, v16
    v_dot2_f32_f16 v17, v27, v35, v17
    v_dot2_f32_f16 v18, v27, v39, v18
    v_dot2_f32_f16 v19, v27, v43, v19
    s_sub_u32 s20, s20, 1
    s_cmp_eq_u32 s20, 0
    s_cbranch_scc1 .Lreduce
    s_add_u32 s4, s4, 256
    s_add_u32 s6, s6, 256
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[24:27], v1, s[40:43], s4 offen offset:0
    buffer_load_b128 v[28:31], v2, s[44:47], s6 offen offset:0
    buffer_load_b128 v[32:35], v3, s[44:47], s6 offen offset:0
    buffer_load_b128 v[36:39], v4, s[44:47], s6 offen offset:0
    buffer_load_b128 v[40:43], v5, s[44:47], s6 offen offset:0
    s_branch .Lcore
.Lreduce:
    v_add_f32_dpp v16, v16, v16 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v17, v17, v17 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v18, v18, v18 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v19, v19, v19 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v16, v16, v16 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v17, v17, v17 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v18, v18, v18 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v19, v19, v19 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v16, v16, v16 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v17, v17, v17 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v18, v18, v18 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v19, v19, v19 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v16, v16, v16 row_xmask:8 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v17, v17, v17 row_xmask:8 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v18, v18, v18 row_xmask:8 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v19, v19, v19 row_xmask:8 row_mask:0xf bank_mask:0xf
    v_readlane_b32 s24, v16, 0
    v_readlane_b32 s25, v17, 0
    v_readlane_b32 s26, v18, 0
    v_readlane_b32 s27, v19, 0
    v_readlane_b32 s28, v16, 16
    v_readlane_b32 s29, v17, 16
    v_readlane_b32 s30, v18, 16
    v_readlane_b32 s31, v19, 16
    s_and_b32 exec_lo, exec_lo, 0x1
    v_mov_b32 v16, s24
    v_mov_b32 v17, s25
    v_mov_b32 v18, s26
    v_mov_b32 v19, s27
    v_mov_b32 v20, s28
    v_mov_b32 v21, s29
    v_mov_b32 v22, s30
    v_mov_b32 v23, s31
    v_cvt_f16_f32 v16, v16
    v_and_b32 v16, 0xffff, v16
    v_cvt_f16_f32 v17, v17
    v_and_b32 v17, 0xffff, v17
    v_cvt_f16_f32 v18, v18
    v_and_b32 v18, 0xffff, v18
    v_cvt_f16_f32 v19, v19
    v_and_b32 v19, 0xffff, v19
    v_cvt_f16_f32 v20, v20
    v_and_b32 v20, 0xffff, v20
    v_cvt_f16_f32 v21, v21
    v_and_b32 v21, 0xffff, v21
    v_cvt_f16_f32 v22, v22
    v_and_b32 v22, 0xffff, v22
    v_cvt_f16_f32 v23, v23
    v_and_b32 v23, 0xffff, v23
    v_lshl_or_b32 v16, v17, 16, v16
    v_lshl_or_b32 v17, v19, 16, v18
    v_lshl_or_b32 v18, v21, 16, v20
    v_lshl_or_b32 v19, v23, 16, v22
    v_alignbit_b32 v14, v10, v10, 4
    v_cmp_gt_u32_e64 s34, v14, s36
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[16:19], v10, s[48:51], s8 offen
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
.size decode_l16_p2_w1_u1__b128_guard_v1, .Lend-decode_l16_p2_w1_u1__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel decode_l16_p2_w1_u1__b128_guard_v1
.amdhsa_group_segment_fixed_size 0
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 56
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 44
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
    .name: decode_l16_p2_w1_u1__b128_guard_v1
    .symbol: decode_l16_p2_w1_u1__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 44
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [32, 1, 1]
    .max_flat_workgroup_size: 32
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
