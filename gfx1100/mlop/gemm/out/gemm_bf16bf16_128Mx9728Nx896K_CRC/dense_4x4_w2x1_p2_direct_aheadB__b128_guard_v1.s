.amdhsa_code_object_version 6
.text
.globl dense_4x4_w2x1_p2_direct_aheadB__b128_guard_v1
.type dense_4x4_w2x1_p2_direct_aheadB__b128_guard_v1,@function
.p2align 8
dense_4x4_w2x1_p2_direct_aheadB__b128_guard_v1:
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
    s_mov_b32 s46, 17432576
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
    s_mul_hi_u32 s10, s2, 28256363
    s_mul_i32 s11, s10, 152
    s_sub_u32 s11, s2, s11
    s_cmp_ge_u32 s11, 152
    s_cselect_b32 s18, 1, 0
    s_add_u32 s10, s10, s18
    s_mul_i32 s11, s10, 152
    s_sub_u32 s11, s2, s11
    s_mul_i32 s10, s10, 128
    s_mul_i32 s11, s11, 64
    v_and_b32 v1, 31, v0
    v_lshrrev_b32 v2, 5, v0
    v_lshrrev_b32 v3, 0, v2
    v_and_b32 v4, 0, v2
    v_lshl_add_u32 v3, v3, 6, s10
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
    v_add_nc_u32 v18, 32, v7
    v_mul_lo_u32 v18, 1792, v18
    v_add_nc_u32 v19, 48, v7
    v_mul_lo_u32 v19, 1792, v19
    v_add_nc_u32 v20, 0, v8
    v_mul_lo_u32 v20, 1792, v20
    v_add_nc_u32 v21, 16, v8
    v_mul_lo_u32 v21, 1792, v21
    v_add_nc_u32 v22, 32, v8
    v_mul_lo_u32 v22, 1792, v22
    v_add_nc_u32 v23, 48, v8
    v_mul_lo_u32 v23, 1792, v23
    v_lshrrev_b32 v13, 4, v1
    v_lshl_add_u32 v13, v13, 3, v4
    v_mul_lo_u32 v9, 9728, v7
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
    v_cmp_gt_u32_e64 s34, v14, 14224
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v19, v19, 4
    v_cmp_gt_u32_e64 s34, v14, 14224
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v20, v20, 4
    v_cmp_gt_u32_e64 s34, v14, 1089424
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v21, v21, 4
    v_cmp_gt_u32_e64 s34, v14, 1089424
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v22, v22, 4
    v_cmp_gt_u32_e64 s34, v14, 1089424
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v23, v23, 4
    v_cmp_gt_u32_e64 s34, v14, 1089424
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_load_b128 v[184:187], v20, s[44:47], s6 offen offset:0
    buffer_load_b128 v[188:191], v20, s[44:47], s6 offen offset:16
    buffer_load_b128 v[192:195], v21, s[44:47], s6 offen offset:0
    buffer_load_b128 v[196:199], v21, s[44:47], s6 offen offset:16
    buffer_load_b128 v[200:203], v22, s[44:47], s6 offen offset:0
    buffer_load_b128 v[204:207], v22, s[44:47], s6 offen offset:16
    buffer_load_b128 v[208:211], v23, s[44:47], s6 offen offset:0
    buffer_load_b128 v[212:215], v23, s[44:47], s6 offen offset:16
    buffer_load_b128 v[152:155], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[156:159], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[160:163], v17, s[40:43], s4 offen offset:0
    buffer_load_b128 v[164:167], v17, s[40:43], s4 offen offset:16
    buffer_load_b128 v[168:171], v18, s[40:43], s4 offen offset:0
    buffer_load_b128 v[172:175], v18, s[40:43], s4 offen offset:16
    buffer_load_b128 v[176:179], v19, s[40:43], s4 offen offset:0
    buffer_load_b128 v[180:183], v19, s[40:43], s4 offen offset:16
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
    v_mov_b32 v86, 0
    v_mov_b32 v87, 0
    v_mov_b32 v88, 0
    v_mov_b32 v89, 0
    v_mov_b32 v90, 0
    v_mov_b32 v91, 0
    v_mov_b32 v92, 0
    v_mov_b32 v93, 0
    v_mov_b32 v94, 0
    v_mov_b32 v95, 0
    v_mov_b32 v96, 0
    v_mov_b32 v97, 0
    v_mov_b32 v98, 0
    v_mov_b32 v99, 0
    v_mov_b32 v100, 0
    v_mov_b32 v101, 0
    v_mov_b32 v102, 0
    v_mov_b32 v103, 0
    v_mov_b32 v104, 0
    v_mov_b32 v105, 0
    v_mov_b32 v106, 0
    v_mov_b32 v107, 0
    v_mov_b32 v108, 0
    v_mov_b32 v109, 0
    v_mov_b32 v110, 0
    v_mov_b32 v111, 0
    v_mov_b32 v112, 0
    v_mov_b32 v113, 0
    v_mov_b32 v114, 0
    v_mov_b32 v115, 0
    v_mov_b32 v116, 0
    v_mov_b32 v117, 0
    v_mov_b32 v118, 0
    v_mov_b32 v119, 0
    v_mov_b32 v120, 0
    v_mov_b32 v121, 0
    v_mov_b32 v122, 0
    v_mov_b32 v123, 0
    v_mov_b32 v124, 0
    v_mov_b32 v125, 0
    v_mov_b32 v126, 0
    v_mov_b32 v127, 0
    v_mov_b32 v128, 0
    v_mov_b32 v129, 0
    v_mov_b32 v130, 0
    v_mov_b32 v131, 0
    v_mov_b32 v132, 0
    v_mov_b32 v133, 0
    v_mov_b32 v134, 0
    v_mov_b32 v135, 0
    v_mov_b32 v136, 0
    v_mov_b32 v137, 0
    v_mov_b32 v138, 0
    v_mov_b32 v139, 0
    v_mov_b32 v140, 0
    v_mov_b32 v141, 0
    v_mov_b32 v142, 0
    v_mov_b32 v143, 0
    v_mov_b32 v144, 0
    v_mov_b32 v145, 0
    v_mov_b32 v146, 0
    v_mov_b32 v147, 0
    v_mov_b32 v148, 0
    v_mov_b32 v149, 0
    v_mov_b32 v150, 0
    v_mov_b32 v151, 0
    s_mov_b32 s20, 28
.Lcore:
    s_add_u32 s6, s6, 32
    buffer_load_b128 v[216:219], v20, s[44:47], s6 offen offset:0
    buffer_load_b128 v[220:223], v20, s[44:47], s6 offen offset:16
    buffer_load_b128 v[224:227], v21, s[44:47], s6 offen offset:0
    buffer_load_b128 v[228:231], v21, s[44:47], s6 offen offset:16
    buffer_load_b128 v[232:235], v22, s[44:47], s6 offen offset:0
    buffer_load_b128 v[236:239], v22, s[44:47], s6 offen offset:16
    buffer_load_b128 v[240:243], v23, s[44:47], s6 offen offset:0
    buffer_load_b128 v[244:247], v23, s[44:47], s6 offen offset:16
    s_waitcnt vmcnt(14)
    v_wmma_f32_16x16x16_bf16 v[24:31], v[184:191], v[152:159], v[24:31]
    v_wmma_f32_16x16x16_bf16 v[32:39], v[192:199], v[152:159], v[32:39]
    v_wmma_f32_16x16x16_bf16 v[40:47], v[200:207], v[152:159], v[40:47]
    v_wmma_f32_16x16x16_bf16 v[48:55], v[208:215], v[152:159], v[48:55]
    s_waitcnt vmcnt(12)
    v_wmma_f32_16x16x16_bf16 v[56:63], v[184:191], v[160:167], v[56:63]
    v_wmma_f32_16x16x16_bf16 v[64:71], v[192:199], v[160:167], v[64:71]
    v_wmma_f32_16x16x16_bf16 v[72:79], v[200:207], v[160:167], v[72:79]
    v_wmma_f32_16x16x16_bf16 v[80:87], v[208:215], v[160:167], v[80:87]
    s_waitcnt vmcnt(10)
    v_wmma_f32_16x16x16_bf16 v[88:95], v[184:191], v[168:175], v[88:95]
    v_wmma_f32_16x16x16_bf16 v[96:103], v[192:199], v[168:175], v[96:103]
    v_wmma_f32_16x16x16_bf16 v[104:111], v[200:207], v[168:175], v[104:111]
    v_wmma_f32_16x16x16_bf16 v[112:119], v[208:215], v[168:175], v[112:119]
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_bf16 v[120:127], v[184:191], v[176:183], v[120:127]
    v_wmma_f32_16x16x16_bf16 v[128:135], v[192:199], v[176:183], v[128:135]
    v_wmma_f32_16x16x16_bf16 v[136:143], v[200:207], v[176:183], v[136:143]
    v_wmma_f32_16x16x16_bf16 v[144:151], v[208:215], v[176:183], v[144:151]
    s_add_u32 s4, s4, 32
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[152:155], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[156:159], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[160:163], v17, s[40:43], s4 offen offset:0
    buffer_load_b128 v[164:167], v17, s[40:43], s4 offen offset:16
    buffer_load_b128 v[168:171], v18, s[40:43], s4 offen offset:0
    buffer_load_b128 v[172:175], v18, s[40:43], s4 offen offset:16
    buffer_load_b128 v[176:179], v19, s[40:43], s4 offen offset:0
    buffer_load_b128 v[180:183], v19, s[40:43], s4 offen offset:16
    s_sub_u32 s20, s20, 1
    s_cmp_eq_u32 s20, 0
    s_cbranch_scc1 .Ldrain
    s_add_u32 s6, s6, 32
    buffer_load_b128 v[184:187], v20, s[44:47], s6 offen offset:0
    buffer_load_b128 v[188:191], v20, s[44:47], s6 offen offset:16
    buffer_load_b128 v[192:195], v21, s[44:47], s6 offen offset:0
    buffer_load_b128 v[196:199], v21, s[44:47], s6 offen offset:16
    buffer_load_b128 v[200:203], v22, s[44:47], s6 offen offset:0
    buffer_load_b128 v[204:207], v22, s[44:47], s6 offen offset:16
    buffer_load_b128 v[208:211], v23, s[44:47], s6 offen offset:0
    buffer_load_b128 v[212:215], v23, s[44:47], s6 offen offset:16
    s_waitcnt vmcnt(14)
    v_wmma_f32_16x16x16_bf16 v[24:31], v[216:223], v[152:159], v[24:31]
    v_wmma_f32_16x16x16_bf16 v[32:39], v[224:231], v[152:159], v[32:39]
    v_wmma_f32_16x16x16_bf16 v[40:47], v[232:239], v[152:159], v[40:47]
    v_wmma_f32_16x16x16_bf16 v[48:55], v[240:247], v[152:159], v[48:55]
    s_waitcnt vmcnt(12)
    v_wmma_f32_16x16x16_bf16 v[56:63], v[216:223], v[160:167], v[56:63]
    v_wmma_f32_16x16x16_bf16 v[64:71], v[224:231], v[160:167], v[64:71]
    v_wmma_f32_16x16x16_bf16 v[72:79], v[232:239], v[160:167], v[72:79]
    v_wmma_f32_16x16x16_bf16 v[80:87], v[240:247], v[160:167], v[80:87]
    s_waitcnt vmcnt(10)
    v_wmma_f32_16x16x16_bf16 v[88:95], v[216:223], v[168:175], v[88:95]
    v_wmma_f32_16x16x16_bf16 v[96:103], v[224:231], v[168:175], v[96:103]
    v_wmma_f32_16x16x16_bf16 v[104:111], v[232:239], v[168:175], v[104:111]
    v_wmma_f32_16x16x16_bf16 v[112:119], v[240:247], v[168:175], v[112:119]
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_bf16 v[120:127], v[216:223], v[176:183], v[120:127]
    v_wmma_f32_16x16x16_bf16 v[128:135], v[224:231], v[176:183], v[128:135]
    v_wmma_f32_16x16x16_bf16 v[136:143], v[232:239], v[176:183], v[136:143]
    v_wmma_f32_16x16x16_bf16 v[144:151], v[240:247], v[176:183], v[144:151]
    s_add_u32 s4, s4, 32
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[152:155], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[156:159], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[160:163], v17, s[40:43], s4 offen offset:0
    buffer_load_b128 v[164:167], v17, s[40:43], s4 offen offset:16
    buffer_load_b128 v[168:171], v18, s[40:43], s4 offen offset:0
    buffer_load_b128 v[172:175], v18, s[40:43], s4 offen offset:16
    buffer_load_b128 v[176:179], v19, s[40:43], s4 offen offset:0
    buffer_load_b128 v[180:183], v19, s[40:43], s4 offen offset:16
    s_branch .Lcore
.Ldrain:
    s_waitcnt vmcnt(6)
    v_wmma_f32_16x16x16_bf16 v[24:31], v[216:223], v[152:159], v[24:31]
    v_wmma_f32_16x16x16_bf16 v[32:39], v[224:231], v[152:159], v[32:39]
    v_wmma_f32_16x16x16_bf16 v[40:47], v[232:239], v[152:159], v[40:47]
    v_wmma_f32_16x16x16_bf16 v[48:55], v[240:247], v[152:159], v[48:55]
    s_waitcnt vmcnt(4)
    v_wmma_f32_16x16x16_bf16 v[56:63], v[216:223], v[160:167], v[56:63]
    v_wmma_f32_16x16x16_bf16 v[64:71], v[224:231], v[160:167], v[64:71]
    v_wmma_f32_16x16x16_bf16 v[72:79], v[232:239], v[160:167], v[72:79]
    v_wmma_f32_16x16x16_bf16 v[80:87], v[240:247], v[160:167], v[80:87]
    s_waitcnt vmcnt(2)
    v_wmma_f32_16x16x16_bf16 v[88:95], v[216:223], v[168:175], v[88:95]
    v_wmma_f32_16x16x16_bf16 v[96:103], v[224:231], v[168:175], v[96:103]
    v_wmma_f32_16x16x16_bf16 v[104:111], v[232:239], v[168:175], v[104:111]
    v_wmma_f32_16x16x16_bf16 v[112:119], v[240:247], v[168:175], v[112:119]
    s_waitcnt vmcnt(0)
    v_wmma_f32_16x16x16_bf16 v[120:127], v[216:223], v[176:183], v[120:127]
    v_wmma_f32_16x16x16_bf16 v[128:135], v[224:231], v[176:183], v[128:135]
    v_wmma_f32_16x16x16_bf16 v[136:143], v[232:239], v[176:183], v[136:143]
    v_wmma_f32_16x16x16_bf16 v[144:151], v[240:247], v[176:183], v[144:151]
.Lpublish:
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
    v_bfe_u32 v14, v30, 16, 1
    v_add3_u32 v14, v30, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v30, v30
    v_cndmask_b32_e64 v30, v14, 0x7fc00000, s23
    v_lshrrev_b32 v30, 16, v30
    v_bfe_u32 v14, v31, 16, 1
    v_add3_u32 v14, v31, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v31, v31
    v_cndmask_b32_e64 v31, v14, 0x7fc00000, s23
    v_and_or_b32 v24, v25, 0xffff0000, v24
    v_and_or_b32 v25, v27, 0xffff0000, v26
    v_and_or_b32 v26, v29, 0xffff0000, v28
    v_and_or_b32 v27, v31, 0xffff0000, v30
    v_add_nc_u32 v13, 0, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[24:27], v13, s[48:51], s8 offen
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
    v_bfe_u32 v14, v38, 16, 1
    v_add3_u32 v14, v38, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v38, v38
    v_cndmask_b32_e64 v38, v14, 0x7fc00000, s23
    v_lshrrev_b32 v38, 16, v38
    v_bfe_u32 v14, v39, 16, 1
    v_add3_u32 v14, v39, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v39, v39
    v_cndmask_b32_e64 v39, v14, 0x7fc00000, s23
    v_and_or_b32 v32, v33, 0xffff0000, v32
    v_and_or_b32 v33, v35, 0xffff0000, v34
    v_and_or_b32 v34, v37, 0xffff0000, v36
    v_and_or_b32 v35, v39, 0xffff0000, v38
    v_add_nc_u32 v13, 32, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[32:35], v13, s[48:51], s8 offen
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
    v_bfe_u32 v14, v46, 16, 1
    v_add3_u32 v14, v46, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v46, v46
    v_cndmask_b32_e64 v46, v14, 0x7fc00000, s23
    v_lshrrev_b32 v46, 16, v46
    v_bfe_u32 v14, v47, 16, 1
    v_add3_u32 v14, v47, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v47, v47
    v_cndmask_b32_e64 v47, v14, 0x7fc00000, s23
    v_and_or_b32 v40, v41, 0xffff0000, v40
    v_and_or_b32 v41, v43, 0xffff0000, v42
    v_and_or_b32 v42, v45, 0xffff0000, v44
    v_and_or_b32 v43, v47, 0xffff0000, v46
    v_add_nc_u32 v13, 64, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[40:43], v13, s[48:51], s8 offen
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
    v_bfe_u32 v14, v54, 16, 1
    v_add3_u32 v14, v54, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v54, v54
    v_cndmask_b32_e64 v54, v14, 0x7fc00000, s23
    v_lshrrev_b32 v54, 16, v54
    v_bfe_u32 v14, v55, 16, 1
    v_add3_u32 v14, v55, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v55, v55
    v_cndmask_b32_e64 v55, v14, 0x7fc00000, s23
    v_and_or_b32 v48, v49, 0xffff0000, v48
    v_and_or_b32 v49, v51, 0xffff0000, v50
    v_and_or_b32 v50, v53, 0xffff0000, v52
    v_and_or_b32 v51, v55, 0xffff0000, v54
    v_add_nc_u32 v13, 96, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[48:51], v13, s[48:51], s8 offen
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
    v_bfe_u32 v14, v62, 16, 1
    v_add3_u32 v14, v62, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v62, v62
    v_cndmask_b32_e64 v62, v14, 0x7fc00000, s23
    v_lshrrev_b32 v62, 16, v62
    v_bfe_u32 v14, v63, 16, 1
    v_add3_u32 v14, v63, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v63, v63
    v_cndmask_b32_e64 v63, v14, 0x7fc00000, s23
    v_and_or_b32 v56, v57, 0xffff0000, v56
    v_and_or_b32 v57, v59, 0xffff0000, v58
    v_and_or_b32 v58, v61, 0xffff0000, v60
    v_and_or_b32 v59, v63, 0xffff0000, v62
    v_add_nc_u32 v13, 311296, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[56:59], v13, s[48:51], s8 offen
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
    v_bfe_u32 v14, v70, 16, 1
    v_add3_u32 v14, v70, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v70, v70
    v_cndmask_b32_e64 v70, v14, 0x7fc00000, s23
    v_lshrrev_b32 v70, 16, v70
    v_bfe_u32 v14, v71, 16, 1
    v_add3_u32 v14, v71, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v71, v71
    v_cndmask_b32_e64 v71, v14, 0x7fc00000, s23
    v_and_or_b32 v64, v65, 0xffff0000, v64
    v_and_or_b32 v65, v67, 0xffff0000, v66
    v_and_or_b32 v66, v69, 0xffff0000, v68
    v_and_or_b32 v67, v71, 0xffff0000, v70
    v_add_nc_u32 v13, 311328, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[64:67], v13, s[48:51], s8 offen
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
    v_bfe_u32 v14, v78, 16, 1
    v_add3_u32 v14, v78, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v78, v78
    v_cndmask_b32_e64 v78, v14, 0x7fc00000, s23
    v_lshrrev_b32 v78, 16, v78
    v_bfe_u32 v14, v79, 16, 1
    v_add3_u32 v14, v79, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v79, v79
    v_cndmask_b32_e64 v79, v14, 0x7fc00000, s23
    v_and_or_b32 v72, v73, 0xffff0000, v72
    v_and_or_b32 v73, v75, 0xffff0000, v74
    v_and_or_b32 v74, v77, 0xffff0000, v76
    v_and_or_b32 v75, v79, 0xffff0000, v78
    v_add_nc_u32 v13, 311360, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[72:75], v13, s[48:51], s8 offen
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
    v_bfe_u32 v14, v86, 16, 1
    v_add3_u32 v14, v86, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v86, v86
    v_cndmask_b32_e64 v86, v14, 0x7fc00000, s23
    v_lshrrev_b32 v86, 16, v86
    v_bfe_u32 v14, v87, 16, 1
    v_add3_u32 v14, v87, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v87, v87
    v_cndmask_b32_e64 v87, v14, 0x7fc00000, s23
    v_and_or_b32 v80, v81, 0xffff0000, v80
    v_and_or_b32 v81, v83, 0xffff0000, v82
    v_and_or_b32 v82, v85, 0xffff0000, v84
    v_and_or_b32 v83, v87, 0xffff0000, v86
    v_add_nc_u32 v13, 311392, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[80:83], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v88, 16, 1
    v_add3_u32 v14, v88, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v88, v88
    v_cndmask_b32_e64 v88, v14, 0x7fc00000, s23
    v_lshrrev_b32 v88, 16, v88
    v_bfe_u32 v14, v89, 16, 1
    v_add3_u32 v14, v89, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v89, v89
    v_cndmask_b32_e64 v89, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v90, 16, 1
    v_add3_u32 v14, v90, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v90, v90
    v_cndmask_b32_e64 v90, v14, 0x7fc00000, s23
    v_lshrrev_b32 v90, 16, v90
    v_bfe_u32 v14, v91, 16, 1
    v_add3_u32 v14, v91, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v91, v91
    v_cndmask_b32_e64 v91, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v92, 16, 1
    v_add3_u32 v14, v92, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v92, v92
    v_cndmask_b32_e64 v92, v14, 0x7fc00000, s23
    v_lshrrev_b32 v92, 16, v92
    v_bfe_u32 v14, v93, 16, 1
    v_add3_u32 v14, v93, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v93, v93
    v_cndmask_b32_e64 v93, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v94, 16, 1
    v_add3_u32 v14, v94, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v94, v94
    v_cndmask_b32_e64 v94, v14, 0x7fc00000, s23
    v_lshrrev_b32 v94, 16, v94
    v_bfe_u32 v14, v95, 16, 1
    v_add3_u32 v14, v95, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v95, v95
    v_cndmask_b32_e64 v95, v14, 0x7fc00000, s23
    v_and_or_b32 v88, v89, 0xffff0000, v88
    v_and_or_b32 v89, v91, 0xffff0000, v90
    v_and_or_b32 v90, v93, 0xffff0000, v92
    v_and_or_b32 v91, v95, 0xffff0000, v94
    v_add_nc_u32 v13, 622592, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[88:91], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v96, 16, 1
    v_add3_u32 v14, v96, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v96, v96
    v_cndmask_b32_e64 v96, v14, 0x7fc00000, s23
    v_lshrrev_b32 v96, 16, v96
    v_bfe_u32 v14, v97, 16, 1
    v_add3_u32 v14, v97, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v97, v97
    v_cndmask_b32_e64 v97, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v98, 16, 1
    v_add3_u32 v14, v98, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v98, v98
    v_cndmask_b32_e64 v98, v14, 0x7fc00000, s23
    v_lshrrev_b32 v98, 16, v98
    v_bfe_u32 v14, v99, 16, 1
    v_add3_u32 v14, v99, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v99, v99
    v_cndmask_b32_e64 v99, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v100, 16, 1
    v_add3_u32 v14, v100, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v100, v100
    v_cndmask_b32_e64 v100, v14, 0x7fc00000, s23
    v_lshrrev_b32 v100, 16, v100
    v_bfe_u32 v14, v101, 16, 1
    v_add3_u32 v14, v101, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v101, v101
    v_cndmask_b32_e64 v101, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v102, 16, 1
    v_add3_u32 v14, v102, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v102, v102
    v_cndmask_b32_e64 v102, v14, 0x7fc00000, s23
    v_lshrrev_b32 v102, 16, v102
    v_bfe_u32 v14, v103, 16, 1
    v_add3_u32 v14, v103, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v103, v103
    v_cndmask_b32_e64 v103, v14, 0x7fc00000, s23
    v_and_or_b32 v96, v97, 0xffff0000, v96
    v_and_or_b32 v97, v99, 0xffff0000, v98
    v_and_or_b32 v98, v101, 0xffff0000, v100
    v_and_or_b32 v99, v103, 0xffff0000, v102
    v_add_nc_u32 v13, 622624, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[96:99], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v104, 16, 1
    v_add3_u32 v14, v104, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v104, v104
    v_cndmask_b32_e64 v104, v14, 0x7fc00000, s23
    v_lshrrev_b32 v104, 16, v104
    v_bfe_u32 v14, v105, 16, 1
    v_add3_u32 v14, v105, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v105, v105
    v_cndmask_b32_e64 v105, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v106, 16, 1
    v_add3_u32 v14, v106, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v106, v106
    v_cndmask_b32_e64 v106, v14, 0x7fc00000, s23
    v_lshrrev_b32 v106, 16, v106
    v_bfe_u32 v14, v107, 16, 1
    v_add3_u32 v14, v107, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v107, v107
    v_cndmask_b32_e64 v107, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v108, 16, 1
    v_add3_u32 v14, v108, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v108, v108
    v_cndmask_b32_e64 v108, v14, 0x7fc00000, s23
    v_lshrrev_b32 v108, 16, v108
    v_bfe_u32 v14, v109, 16, 1
    v_add3_u32 v14, v109, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v109, v109
    v_cndmask_b32_e64 v109, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v110, 16, 1
    v_add3_u32 v14, v110, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v110, v110
    v_cndmask_b32_e64 v110, v14, 0x7fc00000, s23
    v_lshrrev_b32 v110, 16, v110
    v_bfe_u32 v14, v111, 16, 1
    v_add3_u32 v14, v111, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v111, v111
    v_cndmask_b32_e64 v111, v14, 0x7fc00000, s23
    v_and_or_b32 v104, v105, 0xffff0000, v104
    v_and_or_b32 v105, v107, 0xffff0000, v106
    v_and_or_b32 v106, v109, 0xffff0000, v108
    v_and_or_b32 v107, v111, 0xffff0000, v110
    v_add_nc_u32 v13, 622656, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[104:107], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v112, 16, 1
    v_add3_u32 v14, v112, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v112, v112
    v_cndmask_b32_e64 v112, v14, 0x7fc00000, s23
    v_lshrrev_b32 v112, 16, v112
    v_bfe_u32 v14, v113, 16, 1
    v_add3_u32 v14, v113, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v113, v113
    v_cndmask_b32_e64 v113, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v114, 16, 1
    v_add3_u32 v14, v114, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v114, v114
    v_cndmask_b32_e64 v114, v14, 0x7fc00000, s23
    v_lshrrev_b32 v114, 16, v114
    v_bfe_u32 v14, v115, 16, 1
    v_add3_u32 v14, v115, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v115, v115
    v_cndmask_b32_e64 v115, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v116, 16, 1
    v_add3_u32 v14, v116, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v116, v116
    v_cndmask_b32_e64 v116, v14, 0x7fc00000, s23
    v_lshrrev_b32 v116, 16, v116
    v_bfe_u32 v14, v117, 16, 1
    v_add3_u32 v14, v117, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v117, v117
    v_cndmask_b32_e64 v117, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v118, 16, 1
    v_add3_u32 v14, v118, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v118, v118
    v_cndmask_b32_e64 v118, v14, 0x7fc00000, s23
    v_lshrrev_b32 v118, 16, v118
    v_bfe_u32 v14, v119, 16, 1
    v_add3_u32 v14, v119, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v119, v119
    v_cndmask_b32_e64 v119, v14, 0x7fc00000, s23
    v_and_or_b32 v112, v113, 0xffff0000, v112
    v_and_or_b32 v113, v115, 0xffff0000, v114
    v_and_or_b32 v114, v117, 0xffff0000, v116
    v_and_or_b32 v115, v119, 0xffff0000, v118
    v_add_nc_u32 v13, 622688, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[112:115], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v120, 16, 1
    v_add3_u32 v14, v120, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v120, v120
    v_cndmask_b32_e64 v120, v14, 0x7fc00000, s23
    v_lshrrev_b32 v120, 16, v120
    v_bfe_u32 v14, v121, 16, 1
    v_add3_u32 v14, v121, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v121, v121
    v_cndmask_b32_e64 v121, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v122, 16, 1
    v_add3_u32 v14, v122, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v122, v122
    v_cndmask_b32_e64 v122, v14, 0x7fc00000, s23
    v_lshrrev_b32 v122, 16, v122
    v_bfe_u32 v14, v123, 16, 1
    v_add3_u32 v14, v123, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v123, v123
    v_cndmask_b32_e64 v123, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v124, 16, 1
    v_add3_u32 v14, v124, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v124, v124
    v_cndmask_b32_e64 v124, v14, 0x7fc00000, s23
    v_lshrrev_b32 v124, 16, v124
    v_bfe_u32 v14, v125, 16, 1
    v_add3_u32 v14, v125, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v125, v125
    v_cndmask_b32_e64 v125, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v126, 16, 1
    v_add3_u32 v14, v126, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v126, v126
    v_cndmask_b32_e64 v126, v14, 0x7fc00000, s23
    v_lshrrev_b32 v126, 16, v126
    v_bfe_u32 v14, v127, 16, 1
    v_add3_u32 v14, v127, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v127, v127
    v_cndmask_b32_e64 v127, v14, 0x7fc00000, s23
    v_and_or_b32 v120, v121, 0xffff0000, v120
    v_and_or_b32 v121, v123, 0xffff0000, v122
    v_and_or_b32 v122, v125, 0xffff0000, v124
    v_and_or_b32 v123, v127, 0xffff0000, v126
    v_add_nc_u32 v13, 933888, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[120:123], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v128, 16, 1
    v_add3_u32 v14, v128, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v128, v128
    v_cndmask_b32_e64 v128, v14, 0x7fc00000, s23
    v_lshrrev_b32 v128, 16, v128
    v_bfe_u32 v14, v129, 16, 1
    v_add3_u32 v14, v129, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v129, v129
    v_cndmask_b32_e64 v129, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v130, 16, 1
    v_add3_u32 v14, v130, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v130, v130
    v_cndmask_b32_e64 v130, v14, 0x7fc00000, s23
    v_lshrrev_b32 v130, 16, v130
    v_bfe_u32 v14, v131, 16, 1
    v_add3_u32 v14, v131, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v131, v131
    v_cndmask_b32_e64 v131, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v132, 16, 1
    v_add3_u32 v14, v132, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v132, v132
    v_cndmask_b32_e64 v132, v14, 0x7fc00000, s23
    v_lshrrev_b32 v132, 16, v132
    v_bfe_u32 v14, v133, 16, 1
    v_add3_u32 v14, v133, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v133, v133
    v_cndmask_b32_e64 v133, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v134, 16, 1
    v_add3_u32 v14, v134, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v134, v134
    v_cndmask_b32_e64 v134, v14, 0x7fc00000, s23
    v_lshrrev_b32 v134, 16, v134
    v_bfe_u32 v14, v135, 16, 1
    v_add3_u32 v14, v135, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v135, v135
    v_cndmask_b32_e64 v135, v14, 0x7fc00000, s23
    v_and_or_b32 v128, v129, 0xffff0000, v128
    v_and_or_b32 v129, v131, 0xffff0000, v130
    v_and_or_b32 v130, v133, 0xffff0000, v132
    v_and_or_b32 v131, v135, 0xffff0000, v134
    v_add_nc_u32 v13, 933920, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[128:131], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v136, 16, 1
    v_add3_u32 v14, v136, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v136, v136
    v_cndmask_b32_e64 v136, v14, 0x7fc00000, s23
    v_lshrrev_b32 v136, 16, v136
    v_bfe_u32 v14, v137, 16, 1
    v_add3_u32 v14, v137, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v137, v137
    v_cndmask_b32_e64 v137, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v138, 16, 1
    v_add3_u32 v14, v138, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v138, v138
    v_cndmask_b32_e64 v138, v14, 0x7fc00000, s23
    v_lshrrev_b32 v138, 16, v138
    v_bfe_u32 v14, v139, 16, 1
    v_add3_u32 v14, v139, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v139, v139
    v_cndmask_b32_e64 v139, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v140, 16, 1
    v_add3_u32 v14, v140, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v140, v140
    v_cndmask_b32_e64 v140, v14, 0x7fc00000, s23
    v_lshrrev_b32 v140, 16, v140
    v_bfe_u32 v14, v141, 16, 1
    v_add3_u32 v14, v141, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v141, v141
    v_cndmask_b32_e64 v141, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v142, 16, 1
    v_add3_u32 v14, v142, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v142, v142
    v_cndmask_b32_e64 v142, v14, 0x7fc00000, s23
    v_lshrrev_b32 v142, 16, v142
    v_bfe_u32 v14, v143, 16, 1
    v_add3_u32 v14, v143, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v143, v143
    v_cndmask_b32_e64 v143, v14, 0x7fc00000, s23
    v_and_or_b32 v136, v137, 0xffff0000, v136
    v_and_or_b32 v137, v139, 0xffff0000, v138
    v_and_or_b32 v138, v141, 0xffff0000, v140
    v_and_or_b32 v139, v143, 0xffff0000, v142
    v_add_nc_u32 v13, 933952, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[136:139], v13, s[48:51], s8 offen
    v_bfe_u32 v14, v144, 16, 1
    v_add3_u32 v14, v144, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v144, v144
    v_cndmask_b32_e64 v144, v14, 0x7fc00000, s23
    v_lshrrev_b32 v144, 16, v144
    v_bfe_u32 v14, v145, 16, 1
    v_add3_u32 v14, v145, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v145, v145
    v_cndmask_b32_e64 v145, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v146, 16, 1
    v_add3_u32 v14, v146, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v146, v146
    v_cndmask_b32_e64 v146, v14, 0x7fc00000, s23
    v_lshrrev_b32 v146, 16, v146
    v_bfe_u32 v14, v147, 16, 1
    v_add3_u32 v14, v147, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v147, v147
    v_cndmask_b32_e64 v147, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v148, 16, 1
    v_add3_u32 v14, v148, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v148, v148
    v_cndmask_b32_e64 v148, v14, 0x7fc00000, s23
    v_lshrrev_b32 v148, 16, v148
    v_bfe_u32 v14, v149, 16, 1
    v_add3_u32 v14, v149, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v149, v149
    v_cndmask_b32_e64 v149, v14, 0x7fc00000, s23
    v_bfe_u32 v14, v150, 16, 1
    v_add3_u32 v14, v150, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v150, v150
    v_cndmask_b32_e64 v150, v14, 0x7fc00000, s23
    v_lshrrev_b32 v150, 16, v150
    v_bfe_u32 v14, v151, 16, 1
    v_add3_u32 v14, v151, v14, 0x7fff
    v_cmp_u_f32_e64 s23, v151, v151
    v_cndmask_b32_e64 v151, v14, 0x7fc00000, s23
    v_and_or_b32 v144, v145, 0xffff0000, v144
    v_and_or_b32 v145, v147, 0xffff0000, v146
    v_and_or_b32 v146, v149, 0xffff0000, v148
    v_and_or_b32 v147, v151, 0xffff0000, v150
    v_add_nc_u32 v13, 933984, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 155647
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[144:147], v13, s[48:51], s8 offen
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
.size dense_4x4_w2x1_p2_direct_aheadB__b128_guard_v1, .Lend-dense_4x4_w2x1_p2_direct_aheadB__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel dense_4x4_w2x1_p2_direct_aheadB__b128_guard_v1
.amdhsa_group_segment_fixed_size 0
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 56
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 248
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
    .name: dense_4x4_w2x1_p2_direct_aheadB__b128_guard_v1
    .symbol: dense_4x4_w2x1_p2_direct_aheadB__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 248
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [64, 1, 1]
    .max_flat_workgroup_size: 64
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
