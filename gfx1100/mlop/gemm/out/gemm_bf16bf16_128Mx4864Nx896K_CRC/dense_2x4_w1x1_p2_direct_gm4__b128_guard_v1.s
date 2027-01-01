.amdhsa_code_object_version 6
.text
.globl dense_2x4_w1x1_p2_direct_gm4__b128_guard_v1
.type dense_2x4_w1x1_p2_direct_gm4__b128_guard_v1,@function
.p2align 8
dense_2x4_w1x1_p2_direct_gm4__b128_guard_v1:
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
    s_mov_b32 s50, 1245184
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
    s_lshr_b32 s11, s2, 2
    s_and_b32 s10, s2, 3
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
    v_lshlrev_b32 v9, 1, v9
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
    v_bfe_u32 v14, v28, 16, 1
    v_add3_u32 v14, v28, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v28, v28
    v_cndmask_b32_e64 v28, v14, 0x7fc00000, s23
    v_lshrrev_b32 v28, 16, v28
    v_bfe_u32 v14, v29, 16, 1
    v_add3_u32 v14, v29, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v29, v29
    v_cndmask_b32_e64 v29, v14, 0x7fc00000, s23
    v_and_or_b32 v22, v23, 0xffff0000, v22
    v_and_or_b32 v23, v25, 0xffff0000, v24
    v_and_or_b32 v24, v27, 0xffff0000, v26
    v_and_or_b32 v25, v29, 0xffff0000, v28
    v_add_nc_u32 v13, 0, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 77823
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[22:25], v13, s[48:51], s8 offen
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
    v_bfe_u32 v14, v36, 16, 1
    v_add3_u32 v14, v36, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v36, v36
    v_cndmask_b32_e64 v36, v14, 0x7fc00000, s23
    v_lshrrev_b32 v36, 16, v36
    v_bfe_u32 v14, v37, 16, 1
    v_add3_u32 v14, v37, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v37, v37
    v_cndmask_b32_e64 v37, v14, 0x7fc00000, s23
    v_and_or_b32 v30, v31, 0xffff0000, v30
    v_and_or_b32 v31, v33, 0xffff0000, v32
    v_and_or_b32 v32, v35, 0xffff0000, v34
    v_and_or_b32 v33, v37, 0xffff0000, v36
    v_add_nc_u32 v13, 32, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 77823
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[30:33], v13, s[48:51], s8 offen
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
    v_bfe_u32 v14, v44, 16, 1
    v_add3_u32 v14, v44, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v44, v44
    v_cndmask_b32_e64 v44, v14, 0x7fc00000, s23
    v_lshrrev_b32 v44, 16, v44
    v_bfe_u32 v14, v45, 16, 1
    v_add3_u32 v14, v45, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v45, v45
    v_cndmask_b32_e64 v45, v14, 0x7fc00000, s23
    v_and_or_b32 v38, v39, 0xffff0000, v38
    v_and_or_b32 v39, v41, 0xffff0000, v40
    v_and_or_b32 v40, v43, 0xffff0000, v42
    v_and_or_b32 v41, v45, 0xffff0000, v44
    v_add_nc_u32 v13, 64, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 77823
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[38:41], v13, s[48:51], s8 offen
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
    v_bfe_u32 v14, v52, 16, 1
    v_add3_u32 v14, v52, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v52, v52
    v_cndmask_b32_e64 v52, v14, 0x7fc00000, s23
    v_lshrrev_b32 v52, 16, v52
    v_bfe_u32 v14, v53, 16, 1
    v_add3_u32 v14, v53, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v53, v53
    v_cndmask_b32_e64 v53, v14, 0x7fc00000, s23
    v_and_or_b32 v46, v47, 0xffff0000, v46
    v_and_or_b32 v47, v49, 0xffff0000, v48
    v_and_or_b32 v48, v51, 0xffff0000, v50
    v_and_or_b32 v49, v53, 0xffff0000, v52
    v_add_nc_u32 v13, 96, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 77823
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[46:49], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v54, 16, 1
    v_add3_u32 v14, v54, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v54, v54
    v_cndmask_b32_e64 v54, v14, 0x7fc00000, s23
    v_lshrrev_b32 v54, 16, v54
    v_bfe_u32 v14, v55, 16, 1
    v_add3_u32 v14, v55, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v55, v55
    v_cndmask_b32_e64 v55, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v56, 16, 1
    v_add3_u32 v14, v56, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v56, v56
    v_cndmask_b32_e64 v56, v14, 0x7fc00000, s23
    v_lshrrev_b32 v56, 16, v56
    v_bfe_u32 v14, v57, 16, 1
    v_add3_u32 v14, v57, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v57, v57
    v_cndmask_b32_e64 v57, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v58, 16, 1
    v_add3_u32 v14, v58, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v58, v58
    v_cndmask_b32_e64 v58, v14, 0x7fc00000, s23
    v_lshrrev_b32 v58, 16, v58
    v_bfe_u32 v14, v59, 16, 1
    v_add3_u32 v14, v59, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v59, v59
    v_cndmask_b32_e64 v59, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v60, 16, 1
    v_add3_u32 v14, v60, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v60, v60
    v_cndmask_b32_e64 v60, v14, 0x7fc00000, s23
    v_lshrrev_b32 v60, 16, v60
    v_bfe_u32 v14, v61, 16, 1
    v_add3_u32 v14, v61, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v61, v61
    v_cndmask_b32_e64 v61, v14, 0x7fc00000, s23
    v_and_or_b32 v54, v55, 0xffff0000, v54
    v_and_or_b32 v55, v57, 0xffff0000, v56
    v_and_or_b32 v56, v59, 0xffff0000, v58
    v_and_or_b32 v57, v61, 0xffff0000, v60
    v_add_nc_u32 v13, 155648, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 77823
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[54:57], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v62, 16, 1
    v_add3_u32 v14, v62, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v62, v62
    v_cndmask_b32_e64 v62, v14, 0x7fc00000, s23
    v_lshrrev_b32 v62, 16, v62
    v_bfe_u32 v14, v63, 16, 1
    v_add3_u32 v14, v63, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v63, v63
    v_cndmask_b32_e64 v63, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v64, 16, 1
    v_add3_u32 v14, v64, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v64, v64
    v_cndmask_b32_e64 v64, v14, 0x7fc00000, s23
    v_lshrrev_b32 v64, 16, v64
    v_bfe_u32 v14, v65, 16, 1
    v_add3_u32 v14, v65, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v65, v65
    v_cndmask_b32_e64 v65, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v66, 16, 1
    v_add3_u32 v14, v66, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v66, v66
    v_cndmask_b32_e64 v66, v14, 0x7fc00000, s23
    v_lshrrev_b32 v66, 16, v66
    v_bfe_u32 v14, v67, 16, 1
    v_add3_u32 v14, v67, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v67, v67
    v_cndmask_b32_e64 v67, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v68, 16, 1
    v_add3_u32 v14, v68, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v68, v68
    v_cndmask_b32_e64 v68, v14, 0x7fc00000, s23
    v_lshrrev_b32 v68, 16, v68
    v_bfe_u32 v14, v69, 16, 1
    v_add3_u32 v14, v69, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v69, v69
    v_cndmask_b32_e64 v69, v14, 0x7fc00000, s23
    v_and_or_b32 v62, v63, 0xffff0000, v62
    v_and_or_b32 v63, v65, 0xffff0000, v64
    v_and_or_b32 v64, v67, 0xffff0000, v66
    v_and_or_b32 v65, v69, 0xffff0000, v68
    v_add_nc_u32 v13, 155680, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 77823
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[62:65], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v70, 16, 1
    v_add3_u32 v14, v70, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v70, v70
    v_cndmask_b32_e64 v70, v14, 0x7fc00000, s23
    v_lshrrev_b32 v70, 16, v70
    v_bfe_u32 v14, v71, 16, 1
    v_add3_u32 v14, v71, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v71, v71
    v_cndmask_b32_e64 v71, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v72, 16, 1
    v_add3_u32 v14, v72, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v72, v72
    v_cndmask_b32_e64 v72, v14, 0x7fc00000, s23
    v_lshrrev_b32 v72, 16, v72
    v_bfe_u32 v14, v73, 16, 1
    v_add3_u32 v14, v73, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v73, v73
    v_cndmask_b32_e64 v73, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v74, 16, 1
    v_add3_u32 v14, v74, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v74, v74
    v_cndmask_b32_e64 v74, v14, 0x7fc00000, s23
    v_lshrrev_b32 v74, 16, v74
    v_bfe_u32 v14, v75, 16, 1
    v_add3_u32 v14, v75, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v75, v75
    v_cndmask_b32_e64 v75, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v76, 16, 1
    v_add3_u32 v14, v76, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v76, v76
    v_cndmask_b32_e64 v76, v14, 0x7fc00000, s23
    v_lshrrev_b32 v76, 16, v76
    v_bfe_u32 v14, v77, 16, 1
    v_add3_u32 v14, v77, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v77, v77
    v_cndmask_b32_e64 v77, v14, 0x7fc00000, s23
    v_and_or_b32 v70, v71, 0xffff0000, v70
    v_and_or_b32 v71, v73, 0xffff0000, v72
    v_and_or_b32 v72, v75, 0xffff0000, v74
    v_and_or_b32 v73, v77, 0xffff0000, v76
    v_add_nc_u32 v13, 155712, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 77823
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[70:73], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v78, 16, 1
    v_add3_u32 v14, v78, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v78, v78
    v_cndmask_b32_e64 v78, v14, 0x7fc00000, s23
    v_lshrrev_b32 v78, 16, v78
    v_bfe_u32 v14, v79, 16, 1
    v_add3_u32 v14, v79, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v79, v79
    v_cndmask_b32_e64 v79, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v80, 16, 1
    v_add3_u32 v14, v80, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v80, v80
    v_cndmask_b32_e64 v80, v14, 0x7fc00000, s23
    v_lshrrev_b32 v80, 16, v80
    v_bfe_u32 v14, v81, 16, 1
    v_add3_u32 v14, v81, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v81, v81
    v_cndmask_b32_e64 v81, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v82, 16, 1
    v_add3_u32 v14, v82, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v82, v82
    v_cndmask_b32_e64 v82, v14, 0x7fc00000, s23
    v_lshrrev_b32 v82, 16, v82
    v_bfe_u32 v14, v83, 16, 1
    v_add3_u32 v14, v83, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v83, v83
    v_cndmask_b32_e64 v83, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v84, 16, 1
    v_add3_u32 v14, v84, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v84, v84
    v_cndmask_b32_e64 v84, v14, 0x7fc00000, s23
    v_lshrrev_b32 v84, 16, v84
    v_bfe_u32 v14, v85, 16, 1
    v_add3_u32 v14, v85, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v85, v85
    v_cndmask_b32_e64 v85, v14, 0x7fc00000, s23
    v_and_or_b32 v78, v79, 0xffff0000, v78
    v_and_or_b32 v79, v81, 0xffff0000, v80
    v_and_or_b32 v80, v83, 0xffff0000, v82
    v_and_or_b32 v81, v85, 0xffff0000, v84
    v_add_nc_u32 v13, 155744, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 77823
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[78:81], v13, s[48:51], s8 offen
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
.size dense_2x4_w1x1_p2_direct_gm4__b128_guard_v1, .Lend-dense_2x4_w1x1_p2_direct_gm4__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel dense_2x4_w1x1_p2_direct_gm4__b128_guard_v1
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
    .name: dense_2x4_w1x1_p2_direct_gm4__b128_guard_v1
    .symbol: dense_2x4_w1x1_p2_direct_gm4__b128_guard_v1.kd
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
