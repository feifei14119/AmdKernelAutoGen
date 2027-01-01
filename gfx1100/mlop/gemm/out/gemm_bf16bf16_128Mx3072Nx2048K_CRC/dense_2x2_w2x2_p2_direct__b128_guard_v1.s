.amdhsa_code_object_version 6
.text
.globl dense_2x2_w2x2_p2_direct__b128_guard_v1
.type dense_2x2_w2x2_p2_direct__b128_guard_v1,@function
.p2align 8
dense_2x2_w2x2_p2_direct__b128_guard_v1:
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
    s_mov_b32 s50, 786432
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 12582912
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
    s_cmp_eq_u32 s13, 3072
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 3072
    s_cbranch_scc0 .Lendpgm
    s_mul_hi_u32 s10, s2, 89478485
    s_mul_i32 s11, s10, 48
    s_sub_u32 s11, s2, s11
    s_cmp_ge_u32 s11, 48
    s_cselect_b32 s18, 1, 0
    s_add_u32 s10, s10, s18
    s_mul_i32 s11, s10, 48
    s_sub_u32 s11, s2, s11
    s_mul_i32 s10, s10, 64
    s_mul_i32 s11, s11, 64
    v_and_b32 v1, 31, v0
    v_lshrrev_b32 v2, 5, v0
    v_lshrrev_b32 v3, 1, v2
    v_and_b32 v4, 1, v2
    v_lshl_add_u32 v3, v3, 5, s10
    v_lshl_add_u32 v4, v4, 5, s11
    v_and_b32 v5, 15, v1
    v_lshrrev_b32 v6, 1, v5
    v_and_b32 v13, 1, v5
    v_lshl_add_u32 v6, v13, 3, v6
    v_add_nc_u32 v7, v5, v3
    v_add_nc_u32 v8, v6, v4
    v_add_nc_u32 v16, 0, v7
    v_mul_lo_u32 v16, 4096, v16
    v_add_nc_u32 v17, 16, v7
    v_mul_lo_u32 v17, 4096, v17
    v_add_nc_u32 v18, 0, v8
    v_mul_lo_u32 v18, 4096, v18
    v_add_nc_u32 v19, 16, v8
    v_mul_lo_u32 v19, 4096, v19
    v_lshrrev_b32 v13, 4, v1
    v_lshl_add_u32 v13, v13, 3, v4
    v_mul_lo_u32 v9, 3072, v7
    v_add_nc_u32 v9, v13, v9
    v_lshlrev_b32 v9, 1, v9
    v_alignbit_b32 v14, v16, v16, 4
    v_cmp_gt_u32_e64 s34, v14, 32512
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v17, v17, 4
    v_cmp_gt_u32_e64 s34, v14, 32512
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v18, v18, 4
    v_cmp_gt_u32_e64 s34, v14, 786176
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v19, v19, 4
    v_cmp_gt_u32_e64 s34, v14, 786176
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_load_b128 v[52:55], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[56:59], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[60:63], v17, s[40:43], s4 offen offset:0
    buffer_load_b128 v[64:67], v17, s[40:43], s4 offen offset:16
    buffer_load_b128 v[68:71], v18, s[44:47], s6 offen offset:0
    buffer_load_b128 v[72:75], v18, s[44:47], s6 offen offset:16
    buffer_load_b128 v[76:79], v19, s[44:47], s6 offen offset:0
    buffer_load_b128 v[80:83], v19, s[44:47], s6 offen offset:16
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
    v_mov_b32 v48, 0
    v_mov_b32 v49, 0
    v_mov_b32 v50, 0
    v_mov_b32 v51, 0
    s_mov_b32 s20, 64
.Lcore:
    s_add_u32 s4, s4, 32
    s_add_u32 s6, s6, 32
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[84:87], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[88:91], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[92:95], v17, s[40:43], s4 offen offset:0
    buffer_load_b128 v[96:99], v17, s[40:43], s4 offen offset:16
    buffer_load_b128 v[100:103], v18, s[44:47], s6 offen offset:0
    buffer_load_b128 v[104:107], v18, s[44:47], s6 offen offset:16
    buffer_load_b128 v[108:111], v19, s[44:47], s6 offen offset:0
    buffer_load_b128 v[112:115], v19, s[44:47], s6 offen offset:16
    s_waitcnt vmcnt(10)
    v_wmma_f32_16x16x16_bf16 v[20:27], v[68:75], v[52:59], v[20:27]
    v_wmma_f32_16x16x16_bf16 v[36:43], v[68:75], v[60:67], v[36:43]
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_bf16 v[28:35], v[76:83], v[52:59], v[28:35]
    v_wmma_f32_16x16x16_bf16 v[44:51], v[76:83], v[60:67], v[44:51]
    s_sub_u32 s20, s20, 1
    s_cmp_eq_u32 s20, 0
    s_cbranch_scc1 .Ldrain
    s_add_u32 s4, s4, 32
    s_add_u32 s6, s6, 32
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[52:55], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[56:59], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[60:63], v17, s[40:43], s4 offen offset:0
    buffer_load_b128 v[64:67], v17, s[40:43], s4 offen offset:16
    buffer_load_b128 v[68:71], v18, s[44:47], s6 offen offset:0
    buffer_load_b128 v[72:75], v18, s[44:47], s6 offen offset:16
    buffer_load_b128 v[76:79], v19, s[44:47], s6 offen offset:0
    buffer_load_b128 v[80:83], v19, s[44:47], s6 offen offset:16
    s_waitcnt vmcnt(10)
    v_wmma_f32_16x16x16_bf16 v[20:27], v[100:107], v[84:91], v[20:27]
    v_wmma_f32_16x16x16_bf16 v[36:43], v[100:107], v[92:99], v[36:43]
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_bf16 v[28:35], v[108:115], v[84:91], v[28:35]
    v_wmma_f32_16x16x16_bf16 v[44:51], v[108:115], v[92:99], v[44:51]
    s_branch .Lcore
.Ldrain:
    s_waitcnt vmcnt(2)
    v_wmma_f32_16x16x16_bf16 v[20:27], v[100:107], v[84:91], v[20:27]
    v_wmma_f32_16x16x16_bf16 v[36:43], v[100:107], v[92:99], v[36:43]
    s_waitcnt vmcnt(0)
    v_wmma_f32_16x16x16_bf16 v[28:35], v[108:115], v[84:91], v[28:35]
    v_wmma_f32_16x16x16_bf16 v[44:51], v[108:115], v[92:99], v[44:51]
.Lpublish:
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
    v_bfe_u32 v14, v26, 16, 1
    v_add3_u32 v14, v26, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v26, v26
    v_cndmask_b32_e64 v26, v14, 0x7fc00000, s23
    v_lshrrev_b32 v26, 16, v26
    v_bfe_u32 v14, v27, 16, 1
    v_add3_u32 v14, v27, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v27, v27
    v_cndmask_b32_e64 v27, v14, 0x7fc00000, s23
    v_and_or_b32 v20, v21, 0xffff0000, v20
    v_and_or_b32 v21, v23, 0xffff0000, v22
    v_and_or_b32 v22, v25, 0xffff0000, v24
    v_and_or_b32 v23, v27, 0xffff0000, v26
    v_add_nc_u32 v13, 0, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 49151
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[20:23], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v28, 16, 1
    v_add3_u32 v14, v28, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v28, v28
    v_cndmask_b32_e64 v28, v14, 0x7fc00000, s23
    v_lshrrev_b32 v28, 16, v28
    v_bfe_u32 v14, v29, 16, 1
    v_add3_u32 v14, v29, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v29, v29
    v_cndmask_b32_e64 v29, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v30, 16, 1
    v_add3_u32 v14, v30, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v30, v30
    v_cndmask_b32_e64 v30, v14, 0x7fc00000, s23
    v_lshrrev_b32 v30, 16, v30
    v_bfe_u32 v14, v31, 16, 1
    v_add3_u32 v14, v31, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v31, v31
    v_cndmask_b32_e64 v31, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v32, 16, 1
    v_add3_u32 v14, v32, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v32, v32
    v_cndmask_b32_e64 v32, v14, 0x7fc00000, s23
    v_lshrrev_b32 v32, 16, v32
    v_bfe_u32 v14, v33, 16, 1
    v_add3_u32 v14, v33, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v33, v33
    v_cndmask_b32_e64 v33, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v34, 16, 1
    v_add3_u32 v14, v34, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v34, v34
    v_cndmask_b32_e64 v34, v14, 0x7fc00000, s23
    v_lshrrev_b32 v34, 16, v34
    v_bfe_u32 v14, v35, 16, 1
    v_add3_u32 v14, v35, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v35, v35
    v_cndmask_b32_e64 v35, v14, 0x7fc00000, s23
    v_and_or_b32 v28, v29, 0xffff0000, v28
    v_and_or_b32 v29, v31, 0xffff0000, v30
    v_and_or_b32 v30, v33, 0xffff0000, v32
    v_and_or_b32 v31, v35, 0xffff0000, v34
    v_add_nc_u32 v13, 32, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 49151
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[28:31], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v36, 16, 1
    v_add3_u32 v14, v36, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v36, v36
    v_cndmask_b32_e64 v36, v14, 0x7fc00000, s23
    v_lshrrev_b32 v36, 16, v36
    v_bfe_u32 v14, v37, 16, 1
    v_add3_u32 v14, v37, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v37, v37
    v_cndmask_b32_e64 v37, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v38, 16, 1
    v_add3_u32 v14, v38, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v38, v38
    v_cndmask_b32_e64 v38, v14, 0x7fc00000, s23
    v_lshrrev_b32 v38, 16, v38
    v_bfe_u32 v14, v39, 16, 1
    v_add3_u32 v14, v39, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v39, v39
    v_cndmask_b32_e64 v39, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v40, 16, 1
    v_add3_u32 v14, v40, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v40, v40
    v_cndmask_b32_e64 v40, v14, 0x7fc00000, s23
    v_lshrrev_b32 v40, 16, v40
    v_bfe_u32 v14, v41, 16, 1
    v_add3_u32 v14, v41, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v41, v41
    v_cndmask_b32_e64 v41, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v42, 16, 1
    v_add3_u32 v14, v42, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v42, v42
    v_cndmask_b32_e64 v42, v14, 0x7fc00000, s23
    v_lshrrev_b32 v42, 16, v42
    v_bfe_u32 v14, v43, 16, 1
    v_add3_u32 v14, v43, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v43, v43
    v_cndmask_b32_e64 v43, v14, 0x7fc00000, s23
    v_and_or_b32 v36, v37, 0xffff0000, v36
    v_and_or_b32 v37, v39, 0xffff0000, v38
    v_and_or_b32 v38, v41, 0xffff0000, v40
    v_and_or_b32 v39, v43, 0xffff0000, v42
    v_add_nc_u32 v13, 98304, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 49151
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[36:39], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v44, 16, 1
    v_add3_u32 v14, v44, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v44, v44
    v_cndmask_b32_e64 v44, v14, 0x7fc00000, s23
    v_lshrrev_b32 v44, 16, v44
    v_bfe_u32 v14, v45, 16, 1
    v_add3_u32 v14, v45, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v45, v45
    v_cndmask_b32_e64 v45, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v46, 16, 1
    v_add3_u32 v14, v46, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v46, v46
    v_cndmask_b32_e64 v46, v14, 0x7fc00000, s23
    v_lshrrev_b32 v46, 16, v46
    v_bfe_u32 v14, v47, 16, 1
    v_add3_u32 v14, v47, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v47, v47
    v_cndmask_b32_e64 v47, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v48, 16, 1
    v_add3_u32 v14, v48, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v48, v48
    v_cndmask_b32_e64 v48, v14, 0x7fc00000, s23
    v_lshrrev_b32 v48, 16, v48
    v_bfe_u32 v14, v49, 16, 1
    v_add3_u32 v14, v49, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v49, v49
    v_cndmask_b32_e64 v49, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v50, 16, 1
    v_add3_u32 v14, v50, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v50, v50
    v_cndmask_b32_e64 v50, v14, 0x7fc00000, s23
    v_lshrrev_b32 v50, 16, v50
    v_bfe_u32 v14, v51, 16, 1
    v_add3_u32 v14, v51, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v51, v51
    v_cndmask_b32_e64 v51, v14, 0x7fc00000, s23
    v_and_or_b32 v44, v45, 0xffff0000, v44
    v_and_or_b32 v45, v47, 0xffff0000, v46
    v_and_or_b32 v46, v49, 0xffff0000, v48
    v_and_or_b32 v47, v51, 0xffff0000, v50
    v_add_nc_u32 v13, 98336, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 49151
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[44:47], v13, s[48:51], s8 offen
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
.size dense_2x2_w2x2_p2_direct__b128_guard_v1, .Lend-dense_2x2_w2x2_p2_direct__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel dense_2x2_w2x2_p2_direct__b128_guard_v1
.amdhsa_group_segment_fixed_size 0
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 56
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 116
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
    .name: dense_2x2_w2x2_p2_direct__b128_guard_v1
    .symbol: dense_2x2_w2x2_p2_direct__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 116
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [128, 1, 1]
    .max_flat_workgroup_size: 128
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
