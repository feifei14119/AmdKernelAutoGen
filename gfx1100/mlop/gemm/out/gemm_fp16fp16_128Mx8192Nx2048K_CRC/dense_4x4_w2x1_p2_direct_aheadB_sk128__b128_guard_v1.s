.amdhsa_code_object_version 6
.text
.globl dense_4x4_w2x1_p2_direct_aheadB_sk128__b128_guard_v1
.type dense_4x4_w2x1_p2_direct_aheadB_sk128__b128_guard_v1,@function
.p2align 8
dense_4x4_w2x1_p2_direct_aheadB_sk128__b128_guard_v1:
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
    s_mov_b32 s50, 2097152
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
    v_lshrrev_b32 v13, 4, v1
    v_lshl_add_u32 v13, v13, 3, v4
    v_mul_lo_u32 v9, 8192, v7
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
    s_waitcnt vmcnt(14)
    v_wmma_f32_16x16x16_f16 v[24:31], v[184:191], v[152:159], v[24:31]
    v_wmma_f32_16x16x16_f16 v[32:39], v[192:199], v[152:159], v[32:39]
    v_wmma_f32_16x16x16_f16 v[40:47], v[200:207], v[152:159], v[40:47]
    v_wmma_f32_16x16x16_f16 v[48:55], v[208:215], v[152:159], v[48:55]
    s_waitcnt vmcnt(12)
    v_wmma_f32_16x16x16_f16 v[56:63], v[184:191], v[160:167], v[56:63]
    v_wmma_f32_16x16x16_f16 v[64:71], v[192:199], v[160:167], v[64:71]
    v_wmma_f32_16x16x16_f16 v[72:79], v[200:207], v[160:167], v[72:79]
    v_wmma_f32_16x16x16_f16 v[80:87], v[208:215], v[160:167], v[80:87]
    s_waitcnt vmcnt(10)
    v_wmma_f32_16x16x16_f16 v[88:95], v[184:191], v[168:175], v[88:95]
    v_wmma_f32_16x16x16_f16 v[96:103], v[192:199], v[168:175], v[96:103]
    v_wmma_f32_16x16x16_f16 v[104:111], v[200:207], v[168:175], v[104:111]
    v_wmma_f32_16x16x16_f16 v[112:119], v[208:215], v[168:175], v[112:119]
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_f16 v[120:127], v[184:191], v[176:183], v[120:127]
    v_wmma_f32_16x16x16_f16 v[128:135], v[192:199], v[176:183], v[128:135]
    v_wmma_f32_16x16x16_f16 v[136:143], v[200:207], v[176:183], v[136:143]
    v_wmma_f32_16x16x16_f16 v[144:151], v[208:215], v[176:183], v[144:151]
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
    s_waitcnt vmcnt(14)
    v_wmma_f32_16x16x16_f16 v[24:31], v[216:223], v[152:159], v[24:31]
    v_wmma_f32_16x16x16_f16 v[32:39], v[224:231], v[152:159], v[32:39]
    v_wmma_f32_16x16x16_f16 v[40:47], v[232:239], v[152:159], v[40:47]
    v_wmma_f32_16x16x16_f16 v[48:55], v[240:247], v[152:159], v[48:55]
    s_waitcnt vmcnt(12)
    v_wmma_f32_16x16x16_f16 v[56:63], v[216:223], v[160:167], v[56:63]
    v_wmma_f32_16x16x16_f16 v[64:71], v[224:231], v[160:167], v[64:71]
    v_wmma_f32_16x16x16_f16 v[72:79], v[232:239], v[160:167], v[72:79]
    v_wmma_f32_16x16x16_f16 v[80:87], v[240:247], v[160:167], v[80:87]
    s_waitcnt vmcnt(10)
    v_wmma_f32_16x16x16_f16 v[88:95], v[216:223], v[168:175], v[88:95]
    v_wmma_f32_16x16x16_f16 v[96:103], v[224:231], v[168:175], v[96:103]
    v_wmma_f32_16x16x16_f16 v[104:111], v[232:239], v[168:175], v[104:111]
    v_wmma_f32_16x16x16_f16 v[112:119], v[240:247], v[168:175], v[112:119]
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_f16 v[120:127], v[216:223], v[176:183], v[120:127]
    v_wmma_f32_16x16x16_f16 v[128:135], v[224:231], v[176:183], v[128:135]
    v_wmma_f32_16x16x16_f16 v[136:143], v[232:239], v[176:183], v[136:143]
    v_wmma_f32_16x16x16_f16 v[144:151], v[240:247], v[176:183], v[144:151]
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
    s_waitcnt vmcnt(6)
    v_wmma_f32_16x16x16_f16 v[24:31], v[216:223], v[152:159], v[24:31]
    v_wmma_f32_16x16x16_f16 v[32:39], v[224:231], v[152:159], v[32:39]
    v_wmma_f32_16x16x16_f16 v[40:47], v[232:239], v[152:159], v[40:47]
    v_wmma_f32_16x16x16_f16 v[48:55], v[240:247], v[152:159], v[48:55]
    s_waitcnt vmcnt(4)
    v_wmma_f32_16x16x16_f16 v[56:63], v[216:223], v[160:167], v[56:63]
    v_wmma_f32_16x16x16_f16 v[64:71], v[224:231], v[160:167], v[64:71]
    v_wmma_f32_16x16x16_f16 v[72:79], v[232:239], v[160:167], v[72:79]
    v_wmma_f32_16x16x16_f16 v[80:87], v[240:247], v[160:167], v[80:87]
    s_waitcnt vmcnt(2)
    v_wmma_f32_16x16x16_f16 v[88:95], v[216:223], v[168:175], v[88:95]
    v_wmma_f32_16x16x16_f16 v[96:103], v[224:231], v[168:175], v[96:103]
    v_wmma_f32_16x16x16_f16 v[104:111], v[232:239], v[168:175], v[104:111]
    v_wmma_f32_16x16x16_f16 v[112:119], v[240:247], v[168:175], v[112:119]
    s_waitcnt vmcnt(0)
    v_wmma_f32_16x16x16_f16 v[120:127], v[216:223], v[176:183], v[120:127]
    v_wmma_f32_16x16x16_f16 v[128:135], v[224:231], v[176:183], v[128:135]
    v_wmma_f32_16x16x16_f16 v[136:143], v[232:239], v[176:183], v[136:143]
    v_wmma_f32_16x16x16_f16 v[144:151], v[240:247], v[176:183], v[144:151]
.Lpublish:
    v_cvt_f16_f32 v24, v24
    v_and_b32 v24, 0xffff, v24
    v_cvt_f16_f32 v25, v25
    v_and_b32 v25, 0xffff, v25
    v_cvt_f16_f32 v26, v26
    v_and_b32 v26, 0xffff, v26
    v_cvt_f16_f32 v27, v27
    v_and_b32 v27, 0xffff, v27
    v_cvt_f16_f32 v28, v28
    v_and_b32 v28, 0xffff, v28
    v_cvt_f16_f32 v29, v29
    v_and_b32 v29, 0xffff, v29
    v_cvt_f16_f32 v30, v30
    v_and_b32 v30, 0xffff, v30
    v_cvt_f16_f32 v31, v31
    v_and_b32 v31, 0xffff, v31
    v_lshl_or_b32 v24, v25, 16, v24
    v_lshl_or_b32 v25, v27, 16, v26
    v_lshl_or_b32 v26, v29, 16, v28
    v_lshl_or_b32 v27, v31, 16, v30
    v_add_nc_u32 v13, 0, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[24:27], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v32, v32
    v_and_b32 v32, 0xffff, v32
    v_cvt_f16_f32 v33, v33
    v_and_b32 v33, 0xffff, v33
    v_cvt_f16_f32 v34, v34
    v_and_b32 v34, 0xffff, v34
    v_cvt_f16_f32 v35, v35
    v_and_b32 v35, 0xffff, v35
    v_cvt_f16_f32 v36, v36
    v_and_b32 v36, 0xffff, v36
    v_cvt_f16_f32 v37, v37
    v_and_b32 v37, 0xffff, v37
    v_cvt_f16_f32 v38, v38
    v_and_b32 v38, 0xffff, v38
    v_cvt_f16_f32 v39, v39
    v_and_b32 v39, 0xffff, v39
    v_lshl_or_b32 v32, v33, 16, v32
    v_lshl_or_b32 v33, v35, 16, v34
    v_lshl_or_b32 v34, v37, 16, v36
    v_lshl_or_b32 v35, v39, 16, v38
    v_add_nc_u32 v13, 32, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[32:35], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v40, v40
    v_and_b32 v40, 0xffff, v40
    v_cvt_f16_f32 v41, v41
    v_and_b32 v41, 0xffff, v41
    v_cvt_f16_f32 v42, v42
    v_and_b32 v42, 0xffff, v42
    v_cvt_f16_f32 v43, v43
    v_and_b32 v43, 0xffff, v43
    v_cvt_f16_f32 v44, v44
    v_and_b32 v44, 0xffff, v44
    v_cvt_f16_f32 v45, v45
    v_and_b32 v45, 0xffff, v45
    v_cvt_f16_f32 v46, v46
    v_and_b32 v46, 0xffff, v46
    v_cvt_f16_f32 v47, v47
    v_and_b32 v47, 0xffff, v47
    v_lshl_or_b32 v40, v41, 16, v40
    v_lshl_or_b32 v41, v43, 16, v42
    v_lshl_or_b32 v42, v45, 16, v44
    v_lshl_or_b32 v43, v47, 16, v46
    v_add_nc_u32 v13, 64, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[40:43], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v48, v48
    v_and_b32 v48, 0xffff, v48
    v_cvt_f16_f32 v49, v49
    v_and_b32 v49, 0xffff, v49
    v_cvt_f16_f32 v50, v50
    v_and_b32 v50, 0xffff, v50
    v_cvt_f16_f32 v51, v51
    v_and_b32 v51, 0xffff, v51
    v_cvt_f16_f32 v52, v52
    v_and_b32 v52, 0xffff, v52
    v_cvt_f16_f32 v53, v53
    v_and_b32 v53, 0xffff, v53
    v_cvt_f16_f32 v54, v54
    v_and_b32 v54, 0xffff, v54
    v_cvt_f16_f32 v55, v55
    v_and_b32 v55, 0xffff, v55
    v_lshl_or_b32 v48, v49, 16, v48
    v_lshl_or_b32 v49, v51, 16, v50
    v_lshl_or_b32 v50, v53, 16, v52
    v_lshl_or_b32 v51, v55, 16, v54
    v_add_nc_u32 v13, 96, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[48:51], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v56, v56
    v_and_b32 v56, 0xffff, v56
    v_cvt_f16_f32 v57, v57
    v_and_b32 v57, 0xffff, v57
    v_cvt_f16_f32 v58, v58
    v_and_b32 v58, 0xffff, v58
    v_cvt_f16_f32 v59, v59
    v_and_b32 v59, 0xffff, v59
    v_cvt_f16_f32 v60, v60
    v_and_b32 v60, 0xffff, v60
    v_cvt_f16_f32 v61, v61
    v_and_b32 v61, 0xffff, v61
    v_cvt_f16_f32 v62, v62
    v_and_b32 v62, 0xffff, v62
    v_cvt_f16_f32 v63, v63
    v_and_b32 v63, 0xffff, v63
    v_lshl_or_b32 v56, v57, 16, v56
    v_lshl_or_b32 v57, v59, 16, v58
    v_lshl_or_b32 v58, v61, 16, v60
    v_lshl_or_b32 v59, v63, 16, v62
    v_add_nc_u32 v13, 262144, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[56:59], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v64, v64
    v_and_b32 v64, 0xffff, v64
    v_cvt_f16_f32 v65, v65
    v_and_b32 v65, 0xffff, v65
    v_cvt_f16_f32 v66, v66
    v_and_b32 v66, 0xffff, v66
    v_cvt_f16_f32 v67, v67
    v_and_b32 v67, 0xffff, v67
    v_cvt_f16_f32 v68, v68
    v_and_b32 v68, 0xffff, v68
    v_cvt_f16_f32 v69, v69
    v_and_b32 v69, 0xffff, v69
    v_cvt_f16_f32 v70, v70
    v_and_b32 v70, 0xffff, v70
    v_cvt_f16_f32 v71, v71
    v_and_b32 v71, 0xffff, v71
    v_lshl_or_b32 v64, v65, 16, v64
    v_lshl_or_b32 v65, v67, 16, v66
    v_lshl_or_b32 v66, v69, 16, v68
    v_lshl_or_b32 v67, v71, 16, v70
    v_add_nc_u32 v13, 262176, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[64:67], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v72, v72
    v_and_b32 v72, 0xffff, v72
    v_cvt_f16_f32 v73, v73
    v_and_b32 v73, 0xffff, v73
    v_cvt_f16_f32 v74, v74
    v_and_b32 v74, 0xffff, v74
    v_cvt_f16_f32 v75, v75
    v_and_b32 v75, 0xffff, v75
    v_cvt_f16_f32 v76, v76
    v_and_b32 v76, 0xffff, v76
    v_cvt_f16_f32 v77, v77
    v_and_b32 v77, 0xffff, v77
    v_cvt_f16_f32 v78, v78
    v_and_b32 v78, 0xffff, v78
    v_cvt_f16_f32 v79, v79
    v_and_b32 v79, 0xffff, v79
    v_lshl_or_b32 v72, v73, 16, v72
    v_lshl_or_b32 v73, v75, 16, v74
    v_lshl_or_b32 v74, v77, 16, v76
    v_lshl_or_b32 v75, v79, 16, v78
    v_add_nc_u32 v13, 262208, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[72:75], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v80, v80
    v_and_b32 v80, 0xffff, v80
    v_cvt_f16_f32 v81, v81
    v_and_b32 v81, 0xffff, v81
    v_cvt_f16_f32 v82, v82
    v_and_b32 v82, 0xffff, v82
    v_cvt_f16_f32 v83, v83
    v_and_b32 v83, 0xffff, v83
    v_cvt_f16_f32 v84, v84
    v_and_b32 v84, 0xffff, v84
    v_cvt_f16_f32 v85, v85
    v_and_b32 v85, 0xffff, v85
    v_cvt_f16_f32 v86, v86
    v_and_b32 v86, 0xffff, v86
    v_cvt_f16_f32 v87, v87
    v_and_b32 v87, 0xffff, v87
    v_lshl_or_b32 v80, v81, 16, v80
    v_lshl_or_b32 v81, v83, 16, v82
    v_lshl_or_b32 v82, v85, 16, v84
    v_lshl_or_b32 v83, v87, 16, v86
    v_add_nc_u32 v13, 262240, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[80:83], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v88, v88
    v_and_b32 v88, 0xffff, v88
    v_cvt_f16_f32 v89, v89
    v_and_b32 v89, 0xffff, v89
    v_cvt_f16_f32 v90, v90
    v_and_b32 v90, 0xffff, v90
    v_cvt_f16_f32 v91, v91
    v_and_b32 v91, 0xffff, v91
    v_cvt_f16_f32 v92, v92
    v_and_b32 v92, 0xffff, v92
    v_cvt_f16_f32 v93, v93
    v_and_b32 v93, 0xffff, v93
    v_cvt_f16_f32 v94, v94
    v_and_b32 v94, 0xffff, v94
    v_cvt_f16_f32 v95, v95
    v_and_b32 v95, 0xffff, v95
    v_lshl_or_b32 v88, v89, 16, v88
    v_lshl_or_b32 v89, v91, 16, v90
    v_lshl_or_b32 v90, v93, 16, v92
    v_lshl_or_b32 v91, v95, 16, v94
    v_add_nc_u32 v13, 524288, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[88:91], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v96, v96
    v_and_b32 v96, 0xffff, v96
    v_cvt_f16_f32 v97, v97
    v_and_b32 v97, 0xffff, v97
    v_cvt_f16_f32 v98, v98
    v_and_b32 v98, 0xffff, v98
    v_cvt_f16_f32 v99, v99
    v_and_b32 v99, 0xffff, v99
    v_cvt_f16_f32 v100, v100
    v_and_b32 v100, 0xffff, v100
    v_cvt_f16_f32 v101, v101
    v_and_b32 v101, 0xffff, v101
    v_cvt_f16_f32 v102, v102
    v_and_b32 v102, 0xffff, v102
    v_cvt_f16_f32 v103, v103
    v_and_b32 v103, 0xffff, v103
    v_lshl_or_b32 v96, v97, 16, v96
    v_lshl_or_b32 v97, v99, 16, v98
    v_lshl_or_b32 v98, v101, 16, v100
    v_lshl_or_b32 v99, v103, 16, v102
    v_add_nc_u32 v13, 524320, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[96:99], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v104, v104
    v_and_b32 v104, 0xffff, v104
    v_cvt_f16_f32 v105, v105
    v_and_b32 v105, 0xffff, v105
    v_cvt_f16_f32 v106, v106
    v_and_b32 v106, 0xffff, v106
    v_cvt_f16_f32 v107, v107
    v_and_b32 v107, 0xffff, v107
    v_cvt_f16_f32 v108, v108
    v_and_b32 v108, 0xffff, v108
    v_cvt_f16_f32 v109, v109
    v_and_b32 v109, 0xffff, v109
    v_cvt_f16_f32 v110, v110
    v_and_b32 v110, 0xffff, v110
    v_cvt_f16_f32 v111, v111
    v_and_b32 v111, 0xffff, v111
    v_lshl_or_b32 v104, v105, 16, v104
    v_lshl_or_b32 v105, v107, 16, v106
    v_lshl_or_b32 v106, v109, 16, v108
    v_lshl_or_b32 v107, v111, 16, v110
    v_add_nc_u32 v13, 524352, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[104:107], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v112, v112
    v_and_b32 v112, 0xffff, v112
    v_cvt_f16_f32 v113, v113
    v_and_b32 v113, 0xffff, v113
    v_cvt_f16_f32 v114, v114
    v_and_b32 v114, 0xffff, v114
    v_cvt_f16_f32 v115, v115
    v_and_b32 v115, 0xffff, v115
    v_cvt_f16_f32 v116, v116
    v_and_b32 v116, 0xffff, v116
    v_cvt_f16_f32 v117, v117
    v_and_b32 v117, 0xffff, v117
    v_cvt_f16_f32 v118, v118
    v_and_b32 v118, 0xffff, v118
    v_cvt_f16_f32 v119, v119
    v_and_b32 v119, 0xffff, v119
    v_lshl_or_b32 v112, v113, 16, v112
    v_lshl_or_b32 v113, v115, 16, v114
    v_lshl_or_b32 v114, v117, 16, v116
    v_lshl_or_b32 v115, v119, 16, v118
    v_add_nc_u32 v13, 524384, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[112:115], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v120, v120
    v_and_b32 v120, 0xffff, v120
    v_cvt_f16_f32 v121, v121
    v_and_b32 v121, 0xffff, v121
    v_cvt_f16_f32 v122, v122
    v_and_b32 v122, 0xffff, v122
    v_cvt_f16_f32 v123, v123
    v_and_b32 v123, 0xffff, v123
    v_cvt_f16_f32 v124, v124
    v_and_b32 v124, 0xffff, v124
    v_cvt_f16_f32 v125, v125
    v_and_b32 v125, 0xffff, v125
    v_cvt_f16_f32 v126, v126
    v_and_b32 v126, 0xffff, v126
    v_cvt_f16_f32 v127, v127
    v_and_b32 v127, 0xffff, v127
    v_lshl_or_b32 v120, v121, 16, v120
    v_lshl_or_b32 v121, v123, 16, v122
    v_lshl_or_b32 v122, v125, 16, v124
    v_lshl_or_b32 v123, v127, 16, v126
    v_add_nc_u32 v13, 786432, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[120:123], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v128, v128
    v_and_b32 v128, 0xffff, v128
    v_cvt_f16_f32 v129, v129
    v_and_b32 v129, 0xffff, v129
    v_cvt_f16_f32 v130, v130
    v_and_b32 v130, 0xffff, v130
    v_cvt_f16_f32 v131, v131
    v_and_b32 v131, 0xffff, v131
    v_cvt_f16_f32 v132, v132
    v_and_b32 v132, 0xffff, v132
    v_cvt_f16_f32 v133, v133
    v_and_b32 v133, 0xffff, v133
    v_cvt_f16_f32 v134, v134
    v_and_b32 v134, 0xffff, v134
    v_cvt_f16_f32 v135, v135
    v_and_b32 v135, 0xffff, v135
    v_lshl_or_b32 v128, v129, 16, v128
    v_lshl_or_b32 v129, v131, 16, v130
    v_lshl_or_b32 v130, v133, 16, v132
    v_lshl_or_b32 v131, v135, 16, v134
    v_add_nc_u32 v13, 786464, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[128:131], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v136, v136
    v_and_b32 v136, 0xffff, v136
    v_cvt_f16_f32 v137, v137
    v_and_b32 v137, 0xffff, v137
    v_cvt_f16_f32 v138, v138
    v_and_b32 v138, 0xffff, v138
    v_cvt_f16_f32 v139, v139
    v_and_b32 v139, 0xffff, v139
    v_cvt_f16_f32 v140, v140
    v_and_b32 v140, 0xffff, v140
    v_cvt_f16_f32 v141, v141
    v_and_b32 v141, 0xffff, v141
    v_cvt_f16_f32 v142, v142
    v_and_b32 v142, 0xffff, v142
    v_cvt_f16_f32 v143, v143
    v_and_b32 v143, 0xffff, v143
    v_lshl_or_b32 v136, v137, 16, v136
    v_lshl_or_b32 v137, v139, 16, v138
    v_lshl_or_b32 v138, v141, 16, v140
    v_lshl_or_b32 v139, v143, 16, v142
    v_add_nc_u32 v13, 786496, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[136:139], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v144, v144
    v_and_b32 v144, 0xffff, v144
    v_cvt_f16_f32 v145, v145
    v_and_b32 v145, 0xffff, v145
    v_cvt_f16_f32 v146, v146
    v_and_b32 v146, 0xffff, v146
    v_cvt_f16_f32 v147, v147
    v_and_b32 v147, 0xffff, v147
    v_cvt_f16_f32 v148, v148
    v_and_b32 v148, 0xffff, v148
    v_cvt_f16_f32 v149, v149
    v_and_b32 v149, 0xffff, v149
    v_cvt_f16_f32 v150, v150
    v_and_b32 v150, 0xffff, v150
    v_cvt_f16_f32 v151, v151
    v_and_b32 v151, 0xffff, v151
    v_lshl_or_b32 v144, v145, 16, v144
    v_lshl_or_b32 v145, v147, 16, v146
    v_lshl_or_b32 v146, v149, 16, v148
    v_lshl_or_b32 v147, v151, 16, v150
    v_add_nc_u32 v13, 786528, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 131071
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
.size dense_4x4_w2x1_p2_direct_aheadB_sk128__b128_guard_v1, .Lend-dense_4x4_w2x1_p2_direct_aheadB_sk128__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel dense_4x4_w2x1_p2_direct_aheadB_sk128__b128_guard_v1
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
    .name: dense_4x4_w2x1_p2_direct_aheadB_sk128__b128_guard_v1
    .symbol: dense_4x4_w2x1_p2_direct_aheadB_sk128__b128_guard_v1.kd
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
