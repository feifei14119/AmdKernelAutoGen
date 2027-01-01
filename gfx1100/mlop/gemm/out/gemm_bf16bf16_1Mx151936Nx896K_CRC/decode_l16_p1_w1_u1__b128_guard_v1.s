.amdhsa_code_object_version 6
.text
.globl decode_l16_p1_w1_u1__b128_guard_v1
.type decode_l16_p1_w1_u1__b128_guard_v1,@function
.p2align 8
decode_l16_p1_w1_u1__b128_guard_v1:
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
    s_mov_b32 s50, 303872
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 272269312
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
    s_cmp_eq_u32 s13, 151936
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 151936
    s_cbranch_scc0 .Lendpgm
    s_mul_i32 s11, s2, 16
    s_mul_i32 s18, s11, 1792
    s_add_u32 s6, s6, s18
    s_lshl_b32 s18, s11, 1
    s_add_u32 s8, s8, s18
    v_and_b32 v1, 15, v0
    v_lshlrev_b32 v1, 4, v1
    v_lshrrev_b32 v2, 4, v0
    v_lshlrev_b32 v2, 3, v2
    v_lshlrev_b32 v10, 1, v2
    v_mul_lo_u32 v2, 1792, v2
    v_add_nc_u32 v2, v1, v2
    v_add_nc_u32 v3, 1792, v2
    v_add_nc_u32 v4, 3584, v2
    v_add_nc_u32 v5, 5376, v2
    v_add_nc_u32 v6, 7168, v2
    v_add_nc_u32 v7, 8960, v2
    v_add_nc_u32 v8, 10752, v2
    v_add_nc_u32 v9, 12544, v2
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
    v_alignbit_b32 v14, v6, v6, 4
    v_cmp_gt_u32_e64 s34, v14, s35
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v7, v7, 4
    v_cmp_gt_u32_e64 s34, v14, s35
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v8, v8, 4
    v_cmp_gt_u32_e64 s34, v14, s35
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v9, v9, 4
    v_cmp_gt_u32_e64 s34, v14, s35
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    s_mul_hi_u32 s21, s2, 613566756
    s_mul_i32 s21, s21, 7
    s_sub_u32 s21, s2, s21
    s_cmp_ge_u32 s21, 7
    s_cselect_b32 s22, 7, 0
    s_sub_u32 s21, s21, s22
    s_mul_i32 s21, s21, 256
    s_mov_b32 s22, s4
    s_mov_b32 s23, s6
    s_add_u32 s4, s22, s21
    s_add_u32 s6, s23, s21
    buffer_load_b128 v[48:51], v1, s[40:43], s4 offen offset:0
    buffer_load_b128 v[52:55], v2, s[44:47], s6 offen offset:0
    buffer_load_b128 v[56:59], v3, s[44:47], s6 offen offset:0
    buffer_load_b128 v[60:63], v4, s[44:47], s6 offen offset:0
    buffer_load_b128 v[64:67], v5, s[44:47], s6 offen offset:0
    buffer_load_b128 v[68:71], v6, s[44:47], s6 offen offset:0
    buffer_load_b128 v[72:75], v7, s[44:47], s6 offen offset:0
    buffer_load_b128 v[76:79], v8, s[44:47], s6 offen offset:0
    buffer_load_b128 v[80:83], v9, s[44:47], s6 offen offset:0
    v_mov_b32 v16, 0
    v_mov_b32 v17, 0
    v_mov_b32 v18, 0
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
    s_mov_b32 s20, 7
.Lcore:
    s_waitcnt vmcnt(0)
    v_dot2_f32_bf16 v16, v48, v52, v16
    v_dot2_f32_bf16 v17, v48, v56, v17
    v_dot2_f32_bf16 v18, v48, v60, v18
    v_dot2_f32_bf16 v19, v48, v64, v19
    v_dot2_f32_bf16 v20, v48, v68, v20
    v_dot2_f32_bf16 v21, v48, v72, v21
    v_dot2_f32_bf16 v22, v48, v76, v22
    v_dot2_f32_bf16 v23, v48, v80, v23
    v_dot2_f32_bf16 v24, v49, v53, v24
    v_dot2_f32_bf16 v25, v49, v57, v25
    v_dot2_f32_bf16 v26, v49, v61, v26
    v_dot2_f32_bf16 v27, v49, v65, v27
    v_dot2_f32_bf16 v28, v49, v69, v28
    v_dot2_f32_bf16 v29, v49, v73, v29
    v_dot2_f32_bf16 v30, v49, v77, v30
    v_dot2_f32_bf16 v31, v49, v81, v31
    v_dot2_f32_bf16 v32, v50, v54, v32
    v_dot2_f32_bf16 v33, v50, v58, v33
    v_dot2_f32_bf16 v34, v50, v62, v34
    v_dot2_f32_bf16 v35, v50, v66, v35
    v_dot2_f32_bf16 v36, v50, v70, v36
    v_dot2_f32_bf16 v37, v50, v74, v37
    v_dot2_f32_bf16 v38, v50, v78, v38
    v_dot2_f32_bf16 v39, v50, v82, v39
    v_dot2_f32_bf16 v40, v51, v55, v40
    v_dot2_f32_bf16 v41, v51, v59, v41
    v_dot2_f32_bf16 v42, v51, v63, v42
    v_dot2_f32_bf16 v43, v51, v67, v43
    v_dot2_f32_bf16 v44, v51, v71, v44
    v_dot2_f32_bf16 v45, v51, v75, v45
    v_dot2_f32_bf16 v46, v51, v79, v46
    v_dot2_f32_bf16 v47, v51, v83, v47
    s_sub_u32 s20, s20, 1
    s_cmp_eq_u32 s20, 0
    s_cbranch_scc1 .Lreduce
    s_add_u32 s21, s21, 256
    s_cmp_eq_u32 s21, 1792
    s_cselect_b32 s21, 0, s21
    s_add_u32 s4, s22, s21
    s_add_u32 s6, s23, s21
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[48:51], v1, s[40:43], s4 offen offset:0
    buffer_load_b128 v[52:55], v2, s[44:47], s6 offen offset:0
    buffer_load_b128 v[56:59], v3, s[44:47], s6 offen offset:0
    buffer_load_b128 v[60:63], v4, s[44:47], s6 offen offset:0
    buffer_load_b128 v[64:67], v5, s[44:47], s6 offen offset:0
    buffer_load_b128 v[68:71], v6, s[44:47], s6 offen offset:0
    buffer_load_b128 v[72:75], v7, s[44:47], s6 offen offset:0
    buffer_load_b128 v[76:79], v8, s[44:47], s6 offen offset:0
    buffer_load_b128 v[80:83], v9, s[44:47], s6 offen offset:0
    s_branch .Lcore
.Lreduce:
    v_add_f32 v16, v16, v32
    v_add_f32 v17, v17, v33
    v_add_f32 v18, v18, v34
    v_add_f32 v19, v19, v35
    v_add_f32 v20, v20, v36
    v_add_f32 v21, v21, v37
    v_add_f32 v22, v22, v38
    v_add_f32 v23, v23, v39
    v_add_f32 v24, v24, v40
    v_add_f32 v25, v25, v41
    v_add_f32 v26, v26, v42
    v_add_f32 v27, v27, v43
    v_add_f32 v28, v28, v44
    v_add_f32 v29, v29, v45
    v_add_f32 v30, v30, v46
    v_add_f32 v31, v31, v47
    v_add_f32 v16, v16, v24
    v_add_f32 v17, v17, v25
    v_add_f32 v18, v18, v26
    v_add_f32 v19, v19, v27
    v_add_f32 v20, v20, v28
    v_add_f32 v21, v21, v29
    v_add_f32 v22, v22, v30
    v_add_f32 v23, v23, v31
    v_add_f32_dpp v16, v16, v16 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v17, v17, v17 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v18, v18, v18 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v19, v19, v19 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v20, v20, v20 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v21, v21, v21 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v22, v22, v22 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v23, v23, v23 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v16, v16, v16 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v17, v17, v17 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v18, v18, v18 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v19, v19, v19 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v20, v20, v20 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v21, v21, v21 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v22, v22, v22 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v23, v23, v23 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v16, v16, v16 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v17, v17, v17 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v18, v18, v18 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v19, v19, v19 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v20, v20, v20 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v21, v21, v21 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v22, v22, v22 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v23, v23, v23 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v16, v16, v16 row_xmask:8 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v17, v17, v17 row_xmask:8 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v18, v18, v18 row_xmask:8 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v19, v19, v19 row_xmask:8 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v20, v20, v20 row_xmask:8 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v21, v21, v21 row_xmask:8 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v22, v22, v22 row_xmask:8 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v23, v23, v23 row_xmask:8 row_mask:0xf bank_mask:0xf
    s_and_b32 exec_lo, exec_lo, 0x10001
    v_bfe_u32 v14, v16, 16, 1
    v_add3_u32 v14, v16, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v16, v16
    v_or_b32 v15, 0x00400000, v16
    v_cndmask_b32_e64 v14, v14, v15, s23
    v_lshrrev_b32 v16, 16, v14
    v_bfe_u32 v14, v17, 16, 1
    v_add3_u32 v14, v17, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v17, v17
    v_or_b32 v15, 0x00400000, v17
    v_cndmask_b32_e64 v14, v14, v15, s23
    v_lshrrev_b32 v17, 16, v14
    v_bfe_u32 v14, v18, 16, 1
    v_add3_u32 v14, v18, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v18, v18
    v_or_b32 v15, 0x00400000, v18
    v_cndmask_b32_e64 v14, v14, v15, s23
    v_lshrrev_b32 v18, 16, v14
    v_bfe_u32 v14, v19, 16, 1
    v_add3_u32 v14, v19, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v19, v19
    v_or_b32 v15, 0x00400000, v19
    v_cndmask_b32_e64 v14, v14, v15, s23
    v_lshrrev_b32 v19, 16, v14
    v_bfe_u32 v14, v20, 16, 1
    v_add3_u32 v14, v20, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v20, v20
    v_or_b32 v15, 0x00400000, v20
    v_cndmask_b32_e64 v14, v14, v15, s23
    v_lshrrev_b32 v20, 16, v14
    v_bfe_u32 v14, v21, 16, 1
    v_add3_u32 v14, v21, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v21, v21
    v_or_b32 v15, 0x00400000, v21
    v_cndmask_b32_e64 v14, v14, v15, s23
    v_lshrrev_b32 v21, 16, v14
    v_bfe_u32 v14, v22, 16, 1
    v_add3_u32 v14, v22, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v22, v22
    v_or_b32 v15, 0x00400000, v22
    v_cndmask_b32_e64 v14, v14, v15, s23
    v_lshrrev_b32 v22, 16, v14
    v_bfe_u32 v14, v23, 16, 1
    v_add3_u32 v14, v23, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v23, v23
    v_or_b32 v15, 0x00400000, v23
    v_cndmask_b32_e64 v14, v14, v15, s23
    v_lshrrev_b32 v23, 16, v14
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
.size decode_l16_p1_w1_u1__b128_guard_v1, .Lend-decode_l16_p1_w1_u1__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel decode_l16_p1_w1_u1__b128_guard_v1
.amdhsa_group_segment_fixed_size 0
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 56
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 84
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
    .name: decode_l16_p1_w1_u1__b128_guard_v1
    .symbol: decode_l16_p1_w1_u1__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 84
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [32, 1, 1]
    .max_flat_workgroup_size: 32
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
