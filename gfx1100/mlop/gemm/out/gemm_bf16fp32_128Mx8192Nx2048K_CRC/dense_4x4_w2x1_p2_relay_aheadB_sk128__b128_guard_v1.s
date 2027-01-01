.amdhsa_code_object_version 6
.text
.globl dense_4x4_w2x1_p2_relay_aheadB_sk128__b128_guard_v1
.type dense_4x4_w2x1_p2_relay_aheadB_sk128__b128_guard_v1,@function
.p2align 8
dense_4x4_w2x1_p2_relay_aheadB_sk128__b128_guard_v1:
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
    s_mov_b32 s50, 4194304
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 33554432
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
    s_cmp_eq_u32 s13, 8192
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 8192
    s_cbranch_scc0 .Lendpgm
    s_lshr_b32 s10, s2, 7
    s_and_b32 s11, s2, 127
    s_mul_i32 s10, s10, 128
    s_mul_i32 s11, s11, 64
    s_lshr_b32 s4, s11, 6
    s_mul_i32 s4, s4, 256
    s_and_b32 s4, s4, 4095
    s_mov_b32 s6, s4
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
    v_mul_lo_u32 v16, 4096, v16
    v_add_nc_u32 v17, 16, v7
    v_mul_lo_u32 v17, 4096, v17
    v_add_nc_u32 v18, 32, v7
    v_mul_lo_u32 v18, 4096, v18
    v_add_nc_u32 v19, 48, v7
    v_mul_lo_u32 v19, 4096, v19
    v_add_nc_u32 v20, 0, v8
    v_mul_lo_u32 v20, 4096, v20
    v_add_nc_u32 v21, 16, v8
    v_mul_lo_u32 v21, 4096, v21
    v_add_nc_u32 v22, 32, v8
    v_mul_lo_u32 v22, 4096, v22
    v_add_nc_u32 v23, 48, v8
    v_mul_lo_u32 v23, 4096, v23
    v_lshlrev_b32 v12, 11, v2
    v_lshl_add_u32 v11, v5, 6, v12
    v_and_b32 v13, 16, v1
    v_lshl_add_u32 v11, v13, 1, v11
    v_lshl_add_u32 v12, v1, 4, v12
    v_lshrrev_b32 v7, 2, v1
    v_add_nc_u32 v7, v7, v3
    v_and_b32 v13, 3, v1
    v_lshl_add_u32 v13, v13, 2, v4
    v_mul_lo_u32 v9, 8192, v7
    v_add_nc_u32 v9, v13, v9
    v_lshlrev_b32 v9, 2, v9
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
    v_cmp_gt_u32_e64 s34, v14, 32512
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v19, v19, 4
    v_cmp_gt_u32_e64 s34, v14, 32512
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v20, v20, 4
    v_cmp_gt_u32_e64 s34, v14, 2096896
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v21, v21, 4
    v_cmp_gt_u32_e64 s34, v14, 2096896
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v22, v22, 4
    v_cmp_gt_u32_e64 s34, v14, 2096896
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v23, v23, 4
    v_cmp_gt_u32_e64 s34, v14, 2096896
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
    s_mov_b32 s20, 64
.Lcore:
    s_add_u32 s6, s6, 32
    s_and_b32 s6, s6, 4095
    buffer_load_b128 v[216:219], v20, s[44:47], s6 offen offset:0
    buffer_load_b128 v[220:223], v20, s[44:47], s6 offen offset:16
    buffer_load_b128 v[224:227], v21, s[44:47], s6 offen offset:0
    buffer_load_b128 v[228:231], v21, s[44:47], s6 offen offset:16
    buffer_load_b128 v[232:235], v22, s[44:47], s6 offen offset:0
    buffer_load_b128 v[236:239], v22, s[44:47], s6 offen offset:16
    buffer_load_b128 v[240:243], v23, s[44:47], s6 offen offset:0
    buffer_load_b128 v[244:247], v23, s[44:47], s6 offen offset:16
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_bf16 v[24:31], v[184:191], v[152:159], v[24:31]
    v_wmma_f32_16x16x16_bf16 v[56:63], v[184:191], v[160:167], v[56:63]
    v_wmma_f32_16x16x16_bf16 v[88:95], v[184:191], v[168:175], v[88:95]
    v_wmma_f32_16x16x16_bf16 v[120:127], v[184:191], v[176:183], v[120:127]
    v_wmma_f32_16x16x16_bf16 v[32:39], v[192:199], v[152:159], v[32:39]
    v_wmma_f32_16x16x16_bf16 v[64:71], v[192:199], v[160:167], v[64:71]
    v_wmma_f32_16x16x16_bf16 v[96:103], v[192:199], v[168:175], v[96:103]
    v_wmma_f32_16x16x16_bf16 v[128:135], v[192:199], v[176:183], v[128:135]
    v_wmma_f32_16x16x16_bf16 v[40:47], v[200:207], v[152:159], v[40:47]
    v_wmma_f32_16x16x16_bf16 v[72:79], v[200:207], v[160:167], v[72:79]
    v_wmma_f32_16x16x16_bf16 v[104:111], v[200:207], v[168:175], v[104:111]
    v_wmma_f32_16x16x16_bf16 v[136:143], v[200:207], v[176:183], v[136:143]
    v_wmma_f32_16x16x16_bf16 v[48:55], v[208:215], v[152:159], v[48:55]
    v_wmma_f32_16x16x16_bf16 v[80:87], v[208:215], v[160:167], v[80:87]
    v_wmma_f32_16x16x16_bf16 v[112:119], v[208:215], v[168:175], v[112:119]
    v_wmma_f32_16x16x16_bf16 v[144:151], v[208:215], v[176:183], v[144:151]
    s_add_u32 s4, s4, 32
    s_and_b32 s4, s4, 4095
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
    s_and_b32 s6, s6, 4095
    buffer_load_b128 v[184:187], v20, s[44:47], s6 offen offset:0
    buffer_load_b128 v[188:191], v20, s[44:47], s6 offen offset:16
    buffer_load_b128 v[192:195], v21, s[44:47], s6 offen offset:0
    buffer_load_b128 v[196:199], v21, s[44:47], s6 offen offset:16
    buffer_load_b128 v[200:203], v22, s[44:47], s6 offen offset:0
    buffer_load_b128 v[204:207], v22, s[44:47], s6 offen offset:16
    buffer_load_b128 v[208:211], v23, s[44:47], s6 offen offset:0
    buffer_load_b128 v[212:215], v23, s[44:47], s6 offen offset:16
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_bf16 v[24:31], v[216:223], v[152:159], v[24:31]
    v_wmma_f32_16x16x16_bf16 v[56:63], v[216:223], v[160:167], v[56:63]
    v_wmma_f32_16x16x16_bf16 v[88:95], v[216:223], v[168:175], v[88:95]
    v_wmma_f32_16x16x16_bf16 v[120:127], v[216:223], v[176:183], v[120:127]
    v_wmma_f32_16x16x16_bf16 v[32:39], v[224:231], v[152:159], v[32:39]
    v_wmma_f32_16x16x16_bf16 v[64:71], v[224:231], v[160:167], v[64:71]
    v_wmma_f32_16x16x16_bf16 v[96:103], v[224:231], v[168:175], v[96:103]
    v_wmma_f32_16x16x16_bf16 v[128:135], v[224:231], v[176:183], v[128:135]
    v_wmma_f32_16x16x16_bf16 v[40:47], v[232:239], v[152:159], v[40:47]
    v_wmma_f32_16x16x16_bf16 v[72:79], v[232:239], v[160:167], v[72:79]
    v_wmma_f32_16x16x16_bf16 v[104:111], v[232:239], v[168:175], v[104:111]
    v_wmma_f32_16x16x16_bf16 v[136:143], v[232:239], v[176:183], v[136:143]
    v_wmma_f32_16x16x16_bf16 v[48:55], v[240:247], v[152:159], v[48:55]
    v_wmma_f32_16x16x16_bf16 v[80:87], v[240:247], v[160:167], v[80:87]
    v_wmma_f32_16x16x16_bf16 v[112:119], v[240:247], v[168:175], v[112:119]
    v_wmma_f32_16x16x16_bf16 v[144:151], v[240:247], v[176:183], v[144:151]
    s_add_u32 s4, s4, 32
    s_and_b32 s4, s4, 4095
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
    s_waitcnt vmcnt(0)
    v_wmma_f32_16x16x16_bf16 v[24:31], v[216:223], v[152:159], v[24:31]
    v_wmma_f32_16x16x16_bf16 v[56:63], v[216:223], v[160:167], v[56:63]
    v_wmma_f32_16x16x16_bf16 v[88:95], v[216:223], v[168:175], v[88:95]
    v_wmma_f32_16x16x16_bf16 v[120:127], v[216:223], v[176:183], v[120:127]
    v_wmma_f32_16x16x16_bf16 v[32:39], v[224:231], v[152:159], v[32:39]
    v_wmma_f32_16x16x16_bf16 v[64:71], v[224:231], v[160:167], v[64:71]
    v_wmma_f32_16x16x16_bf16 v[96:103], v[224:231], v[168:175], v[96:103]
    v_wmma_f32_16x16x16_bf16 v[128:135], v[224:231], v[176:183], v[128:135]
    v_wmma_f32_16x16x16_bf16 v[40:47], v[232:239], v[152:159], v[40:47]
    v_wmma_f32_16x16x16_bf16 v[72:79], v[232:239], v[160:167], v[72:79]
    v_wmma_f32_16x16x16_bf16 v[104:111], v[232:239], v[168:175], v[104:111]
    v_wmma_f32_16x16x16_bf16 v[136:143], v[232:239], v[176:183], v[136:143]
    v_wmma_f32_16x16x16_bf16 v[48:55], v[240:247], v[152:159], v[48:55]
    v_wmma_f32_16x16x16_bf16 v[80:87], v[240:247], v[160:167], v[80:87]
    v_wmma_f32_16x16x16_bf16 v[112:119], v[240:247], v[168:175], v[112:119]
    v_wmma_f32_16x16x16_bf16 v[144:151], v[240:247], v[176:183], v[144:151]
.Lpublish:
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_store_b128 v11, v[24:27] offset:0
    ds_store_b128 v11, v[28:31] offset:16
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[32:35] offset:1024
    ds_store_b128 v11, v[36:39] offset:1040
    ds_load_b128 v[152:155], v12 offset:0
    ds_load_b128 v[156:159], v12 offset:512
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[40:43] offset:0
    ds_store_b128 v11, v[44:47] offset:16
    ds_load_b128 v[160:163], v12 offset:1024
    ds_load_b128 v[164:167], v12 offset:1536
    v_add_nc_u32 v13, 0, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[152:155], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[156:159], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[48:51] offset:1024
    ds_store_b128 v11, v[52:55] offset:1040
    ds_load_b128 v[152:155], v12 offset:0
    ds_load_b128 v[156:159], v12 offset:512
    v_add_nc_u32 v13, 64, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[160:163], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[164:167], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[56:59] offset:0
    ds_store_b128 v11, v[60:63] offset:16
    ds_load_b128 v[160:163], v12 offset:1024
    ds_load_b128 v[164:167], v12 offset:1536
    v_add_nc_u32 v13, 128, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[152:155], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[156:159], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[64:67] offset:1024
    ds_store_b128 v11, v[68:71] offset:1040
    ds_load_b128 v[152:155], v12 offset:0
    ds_load_b128 v[156:159], v12 offset:512
    v_add_nc_u32 v13, 192, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[160:163], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[164:167], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[72:75] offset:0
    ds_store_b128 v11, v[76:79] offset:16
    ds_load_b128 v[160:163], v12 offset:1024
    ds_load_b128 v[164:167], v12 offset:1536
    v_add_nc_u32 v13, 524288, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[152:155], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[156:159], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[80:83] offset:1024
    ds_store_b128 v11, v[84:87] offset:1040
    ds_load_b128 v[152:155], v12 offset:0
    ds_load_b128 v[156:159], v12 offset:512
    v_add_nc_u32 v13, 524352, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[160:163], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[164:167], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[88:91] offset:0
    ds_store_b128 v11, v[92:95] offset:16
    ds_load_b128 v[160:163], v12 offset:1024
    ds_load_b128 v[164:167], v12 offset:1536
    v_add_nc_u32 v13, 524416, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[152:155], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[156:159], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[96:99] offset:1024
    ds_store_b128 v11, v[100:103] offset:1040
    ds_load_b128 v[152:155], v12 offset:0
    ds_load_b128 v[156:159], v12 offset:512
    v_add_nc_u32 v13, 524480, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[160:163], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[164:167], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[104:107] offset:0
    ds_store_b128 v11, v[108:111] offset:16
    ds_load_b128 v[160:163], v12 offset:1024
    ds_load_b128 v[164:167], v12 offset:1536
    v_add_nc_u32 v13, 1048576, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[152:155], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[156:159], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[112:115] offset:1024
    ds_store_b128 v11, v[116:119] offset:1040
    ds_load_b128 v[152:155], v12 offset:0
    ds_load_b128 v[156:159], v12 offset:512
    v_add_nc_u32 v13, 1048640, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[160:163], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[164:167], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[120:123] offset:0
    ds_store_b128 v11, v[124:127] offset:16
    ds_load_b128 v[160:163], v12 offset:1024
    ds_load_b128 v[164:167], v12 offset:1536
    v_add_nc_u32 v13, 1048704, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[152:155], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[156:159], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[128:131] offset:1024
    ds_store_b128 v11, v[132:135] offset:1040
    ds_load_b128 v[152:155], v12 offset:0
    ds_load_b128 v[156:159], v12 offset:512
    v_add_nc_u32 v13, 1048768, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[160:163], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[164:167], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[136:139] offset:0
    ds_store_b128 v11, v[140:143] offset:16
    ds_load_b128 v[160:163], v12 offset:1024
    ds_load_b128 v[164:167], v12 offset:1536
    v_add_nc_u32 v13, 1572864, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[152:155], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[156:159], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v11, v[144:147] offset:1024
    ds_store_b128 v11, v[148:151] offset:1040
    ds_load_b128 v[152:155], v12 offset:0
    ds_load_b128 v[156:159], v12 offset:512
    v_add_nc_u32 v13, 1572928, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[160:163], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[164:167], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    ds_load_b128 v[160:163], v12 offset:1024
    ds_load_b128 v[164:167], v12 offset:1536
    v_add_nc_u32 v13, 1572992, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[152:155], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[156:159], v13, s[48:51], s8 offen offset:0
    s_waitcnt lgkmcnt(0)
    v_add_nc_u32 v13, 1573056, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[160:163], v13, s[48:51], s8 offen
    v_add_nc_u32 v13, 262144, v13
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 262143
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[164:167], v13, s[48:51], s8 offen offset:0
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
.size dense_4x4_w2x1_p2_relay_aheadB_sk128__b128_guard_v1, .Lend-dense_4x4_w2x1_p2_relay_aheadB_sk128__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel dense_4x4_w2x1_p2_relay_aheadB_sk128__b128_guard_v1
.amdhsa_group_segment_fixed_size 4096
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
    .name: dense_4x4_w2x1_p2_relay_aheadB_sk128__b128_guard_v1
    .symbol: dense_4x4_w2x1_p2_relay_aheadB_sk128__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 4096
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
