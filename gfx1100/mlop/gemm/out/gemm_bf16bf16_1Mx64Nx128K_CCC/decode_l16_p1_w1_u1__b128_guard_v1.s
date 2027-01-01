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
    s_mov_b32 s50, 128
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 16384
    s_mov_b32 s47, 0x31004000
    s_cmp_lt_u32 s41, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s42, 256
    s_mov_b32 s43, 0x31004000
    s_mov_b32 s4, 0
    s_mov_b32 s6, 0
    s_mov_b32 s8, 0
    s_cmp_eq_u32 s12, 1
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
    s_mul_i32 s11, s2, 16
    s_mul_i32 s18, s11, 2
    s_add_u32 s6, s6, s18
    s_lshl_b32 s18, s11, 1
    s_add_u32 s8, s8, s18
    v_and_b32 v1, 15, v0
    v_lshlrev_b32 v1, 4, v1
    v_lshrrev_b32 v2, 4, v0
    v_lshlrev_b32 v2, 3, v2
    v_lshlrev_b32 v10, 1, v2
    v_mul_lo_u32 v11, 64, v1
    v_lshl_add_u32 v2, v2, 1, v11
    v_add_nc_u32 v3, 128, v2
    v_add_nc_u32 v4, 256, v2
    v_add_nc_u32 v5, 384, v2
    v_add_nc_u32 v6, 512, v2
    v_add_nc_u32 v7, 640, v2
    v_add_nc_u32 v8, 768, v2
    v_add_nc_u32 v9, 896, v2
    s_sub_u32 s36, s13, s11
    s_lshr_b32 s35, s36, 3
    s_sub_u32 s35, s35, 1
    s_add_u32 s35, s35, 1016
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
    buffer_load_b128 v[24:27], v1, s[40:43], s4 offen offset:0
    buffer_load_b128 v[28:31], v2, s[44:47], s6 offen offset:0
    buffer_load_b128 v[32:35], v3, s[44:47], s6 offen offset:0
    buffer_load_b128 v[36:39], v4, s[44:47], s6 offen offset:0
    buffer_load_b128 v[40:43], v5, s[44:47], s6 offen offset:0
    buffer_load_b128 v[44:47], v6, s[44:47], s6 offen offset:0
    buffer_load_b128 v[48:51], v7, s[44:47], s6 offen offset:0
    buffer_load_b128 v[52:55], v8, s[44:47], s6 offen offset:0
    buffer_load_b128 v[56:59], v9, s[44:47], s6 offen offset:0
    v_mov_b32 v16, 0
    v_mov_b32 v17, 0
    v_mov_b32 v18, 0
    v_mov_b32 v19, 0
    v_mov_b32 v20, 0
    v_mov_b32 v21, 0
    v_mov_b32 v22, 0
    v_mov_b32 v23, 0
    s_mov_b32 s20, 1
.Lcore:
    s_waitcnt vmcnt(7)
    v_lshlrev_b32 v11, 16, v24
    v_lshlrev_b32 v12, 16, v28
    v_fma_f32 v16, v11, v12, v16
    v_and_b32 v12, 0xffff0000, v28
    v_fma_f32 v17, v11, v12, v17
    v_lshlrev_b32 v12, 16, v29
    v_fma_f32 v18, v11, v12, v18
    v_and_b32 v12, 0xffff0000, v29
    v_fma_f32 v19, v11, v12, v19
    v_lshlrev_b32 v12, 16, v30
    v_fma_f32 v20, v11, v12, v20
    v_and_b32 v12, 0xffff0000, v30
    v_fma_f32 v21, v11, v12, v21
    v_lshlrev_b32 v12, 16, v31
    v_fma_f32 v22, v11, v12, v22
    v_and_b32 v12, 0xffff0000, v31
    v_fma_f32 v23, v11, v12, v23
    s_waitcnt vmcnt(6)
    v_and_b32 v11, 0xffff0000, v24
    v_lshlrev_b32 v12, 16, v32
    v_fma_f32 v16, v11, v12, v16
    v_and_b32 v12, 0xffff0000, v32
    v_fma_f32 v17, v11, v12, v17
    v_lshlrev_b32 v12, 16, v33
    v_fma_f32 v18, v11, v12, v18
    v_and_b32 v12, 0xffff0000, v33
    v_fma_f32 v19, v11, v12, v19
    v_lshlrev_b32 v12, 16, v34
    v_fma_f32 v20, v11, v12, v20
    v_and_b32 v12, 0xffff0000, v34
    v_fma_f32 v21, v11, v12, v21
    v_lshlrev_b32 v12, 16, v35
    v_fma_f32 v22, v11, v12, v22
    v_and_b32 v12, 0xffff0000, v35
    v_fma_f32 v23, v11, v12, v23
    s_waitcnt vmcnt(5)
    v_lshlrev_b32 v11, 16, v25
    v_lshlrev_b32 v12, 16, v36
    v_fma_f32 v16, v11, v12, v16
    v_and_b32 v12, 0xffff0000, v36
    v_fma_f32 v17, v11, v12, v17
    v_lshlrev_b32 v12, 16, v37
    v_fma_f32 v18, v11, v12, v18
    v_and_b32 v12, 0xffff0000, v37
    v_fma_f32 v19, v11, v12, v19
    v_lshlrev_b32 v12, 16, v38
    v_fma_f32 v20, v11, v12, v20
    v_and_b32 v12, 0xffff0000, v38
    v_fma_f32 v21, v11, v12, v21
    v_lshlrev_b32 v12, 16, v39
    v_fma_f32 v22, v11, v12, v22
    v_and_b32 v12, 0xffff0000, v39
    v_fma_f32 v23, v11, v12, v23
    s_waitcnt vmcnt(4)
    v_and_b32 v11, 0xffff0000, v25
    v_lshlrev_b32 v12, 16, v40
    v_fma_f32 v16, v11, v12, v16
    v_and_b32 v12, 0xffff0000, v40
    v_fma_f32 v17, v11, v12, v17
    v_lshlrev_b32 v12, 16, v41
    v_fma_f32 v18, v11, v12, v18
    v_and_b32 v12, 0xffff0000, v41
    v_fma_f32 v19, v11, v12, v19
    v_lshlrev_b32 v12, 16, v42
    v_fma_f32 v20, v11, v12, v20
    v_and_b32 v12, 0xffff0000, v42
    v_fma_f32 v21, v11, v12, v21
    v_lshlrev_b32 v12, 16, v43
    v_fma_f32 v22, v11, v12, v22
    v_and_b32 v12, 0xffff0000, v43
    v_fma_f32 v23, v11, v12, v23
    s_waitcnt vmcnt(3)
    v_lshlrev_b32 v11, 16, v26
    v_lshlrev_b32 v12, 16, v44
    v_fma_f32 v16, v11, v12, v16
    v_and_b32 v12, 0xffff0000, v44
    v_fma_f32 v17, v11, v12, v17
    v_lshlrev_b32 v12, 16, v45
    v_fma_f32 v18, v11, v12, v18
    v_and_b32 v12, 0xffff0000, v45
    v_fma_f32 v19, v11, v12, v19
    v_lshlrev_b32 v12, 16, v46
    v_fma_f32 v20, v11, v12, v20
    v_and_b32 v12, 0xffff0000, v46
    v_fma_f32 v21, v11, v12, v21
    v_lshlrev_b32 v12, 16, v47
    v_fma_f32 v22, v11, v12, v22
    v_and_b32 v12, 0xffff0000, v47
    v_fma_f32 v23, v11, v12, v23
    s_waitcnt vmcnt(2)
    v_and_b32 v11, 0xffff0000, v26
    v_lshlrev_b32 v12, 16, v48
    v_fma_f32 v16, v11, v12, v16
    v_and_b32 v12, 0xffff0000, v48
    v_fma_f32 v17, v11, v12, v17
    v_lshlrev_b32 v12, 16, v49
    v_fma_f32 v18, v11, v12, v18
    v_and_b32 v12, 0xffff0000, v49
    v_fma_f32 v19, v11, v12, v19
    v_lshlrev_b32 v12, 16, v50
    v_fma_f32 v20, v11, v12, v20
    v_and_b32 v12, 0xffff0000, v50
    v_fma_f32 v21, v11, v12, v21
    v_lshlrev_b32 v12, 16, v51
    v_fma_f32 v22, v11, v12, v22
    v_and_b32 v12, 0xffff0000, v51
    v_fma_f32 v23, v11, v12, v23
    s_waitcnt vmcnt(1)
    v_lshlrev_b32 v11, 16, v27
    v_lshlrev_b32 v12, 16, v52
    v_fma_f32 v16, v11, v12, v16
    v_and_b32 v12, 0xffff0000, v52
    v_fma_f32 v17, v11, v12, v17
    v_lshlrev_b32 v12, 16, v53
    v_fma_f32 v18, v11, v12, v18
    v_and_b32 v12, 0xffff0000, v53
    v_fma_f32 v19, v11, v12, v19
    v_lshlrev_b32 v12, 16, v54
    v_fma_f32 v20, v11, v12, v20
    v_and_b32 v12, 0xffff0000, v54
    v_fma_f32 v21, v11, v12, v21
    v_lshlrev_b32 v12, 16, v55
    v_fma_f32 v22, v11, v12, v22
    v_and_b32 v12, 0xffff0000, v55
    v_fma_f32 v23, v11, v12, v23
    s_waitcnt vmcnt(0)
    v_and_b32 v11, 0xffff0000, v27
    v_lshlrev_b32 v12, 16, v56
    v_fma_f32 v16, v11, v12, v16
    v_and_b32 v12, 0xffff0000, v56
    v_fma_f32 v17, v11, v12, v17
    v_lshlrev_b32 v12, 16, v57
    v_fma_f32 v18, v11, v12, v18
    v_and_b32 v12, 0xffff0000, v57
    v_fma_f32 v19, v11, v12, v19
    v_lshlrev_b32 v12, 16, v58
    v_fma_f32 v20, v11, v12, v20
    v_and_b32 v12, 0xffff0000, v58
    v_fma_f32 v21, v11, v12, v21
    v_lshlrev_b32 v12, 16, v59
    v_fma_f32 v22, v11, v12, v22
    v_and_b32 v12, 0xffff0000, v59
    v_fma_f32 v23, v11, v12, v23
.Lreduce:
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
.amdhsa_next_free_vgpr 60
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
    .vgpr_count: 60
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [32, 1, 1]
    .max_flat_workgroup_size: 32
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
