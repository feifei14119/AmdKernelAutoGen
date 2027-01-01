.amdhsa_code_object_version 6
.text
.globl gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_4buff_auto_a61decf98a3fbba1
.type gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_4buff_auto_a61decf98a3fbba1,@function
.p2align 8
gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_4buff_auto_a61decf98a3fbba1:
    s_load_b128 s[4:7], s[0:1], 0
    s_load_b64  s[8:9], s[0:1], 16
    s_load_b32  s10, s[0:1], 28
    s_load_b128 s[12:15], s[0:1], 32
    s_waitcnt lgkmcnt(0)
    s_lshr_b32 s26, s10, 5
    s_mul_i32 s26, s26, 0xaaaaaaab
    s_mov_b32 s16, 0
    s_mov_b32 s17, s2
    s_cmp_lt_u32 s17, s26
    s_cbranch_scc1 .Ldiv_done3
    s_mov_b32 s27, s26
    s_mov_b32 s28, 1
    s_lshr_b32 s29, s17, 1
.Ldiv_align3:
    s_cmp_gt_u32 s27, s29
    s_cbranch_scc1 .Ldiv_scan3
    s_lshl_b32 s27, s27, 1
    s_lshl_b32 s28, s28, 1
    s_branch .Ldiv_align3
.Ldiv_scan3:
    s_cmp_lt_u32 s17, s27
    s_cbranch_scc1 .Ldiv_shift3
    s_sub_u32 s17, s17, s27
    s_or_b32 s16, s16, s28
.Ldiv_shift3:
    s_lshr_b32 s27, s27, 1
    s_lshr_b32 s28, s28, 1
    s_cbranch_scc1 .Ldiv_scan3
.Ldiv_done3:
    s_mul_i32 s16, s16, 96
    s_mul_i32 s17, s17, 96
    s_lshr_b32 s18, s12, 5
    s_lshl_b32 s21, s2, 1
    s_mov_b32 s30, 0
    s_mov_b32 s20, s21
    s_cmp_lt_u32 s20, s18
    s_cbranch_scc1 .Ldiv_done4
    s_mov_b32 s27, s18
    s_mov_b32 s28, 1
    s_lshr_b32 s29, s20, 1
.Ldiv_align4:
    s_cmp_gt_u32 s27, s29
    s_cbranch_scc1 .Ldiv_scan4
    s_lshl_b32 s27, s27, 1
    s_lshl_b32 s28, s28, 1
    s_branch .Ldiv_align4
.Ldiv_scan4:
    s_cmp_lt_u32 s20, s27
    s_cbranch_scc1 .Ldiv_shift4
    s_sub_u32 s20, s20, s27
    s_or_b32 s30, s30, s28
.Ldiv_shift4:
    s_lshr_b32 s27, s27, 1
    s_lshr_b32 s28, s28, 1
    s_cbranch_scc1 .Ldiv_scan4
.Ldiv_done4:
    v_and_b32 v1, 15, v0
    v_bfe_u32 v2, v0, 4, 1
    v_lshrrev_b32 v3, 5, v0
    v_lshrrev_b32 v4, 1, v3
    v_and_b32 v5, 1, v3
    v_mul_lo_u32 v4, 48, v4
    v_mul_lo_u32 v5, 48, v5
    v_lshrrev_b32 v6, 2, v0
    v_and_b32 v7, 3, v0
    v_add_nc_u32 v23, s16, v6
    v_lshlrev_b32 v24, 4, v7
    v_add_nc_u32 v8, 32*0, v23
    v_mul_lo_u32 v8, s13, v8
    v_lshl_add_u32 v8, v8, 1, v24
    v_add_nc_u32 v9, 32*1, v23
    v_mul_lo_u32 v9, s13, v9
    v_lshl_add_u32 v9, v9, 1, v24
    v_add_nc_u32 v10, 32*2, v23
    v_mul_lo_u32 v10, s13, v10
    v_lshl_add_u32 v10, v10, 1, v24
    v_add_nc_u32 v23, s17, v6
    v_lshlrev_b32 v24, 4, v7
    v_add_nc_u32 v11, 32*0, v23
    v_mul_lo_u32 v11, s14, v11
    v_lshl_add_u32 v11, v11, 1, v24
    v_add_nc_u32 v12, 32*1, v23
    v_mul_lo_u32 v12, s14, v12
    v_lshl_add_u32 v12, v12, 1, v24
    v_add_nc_u32 v13, 32*2, v23
    v_mul_lo_u32 v13, s14, v13
    v_lshl_add_u32 v13, v13, 1, v24
    v_lshlrev_b32 v23, 1, v7
    v_xor_b32 v14, v6, v23
    v_lshlrev_b32 v14, 4, v14
    v_mul_lo_u32 v23, 1536, v7
    v_add_nc_u32 v14, v14, v23
    v_add_nc_u32 v26, 6144, v14
    v_add_nc_u32 v23, v4, v1
    v_xor_b32 v15, 2*0, v23
    v_lshlrev_b32 v15, 4, v15
    v_add_nc_u32 v15, 0+0*1536, v15
    v_xor_b32 v16, 2*1, v23
    v_lshlrev_b32 v16, 4, v16
    v_add_nc_u32 v16, 0+1*1536, v16
    v_xor_b32 v17, 2*2, v23
    v_lshlrev_b32 v17, 4, v17
    v_add_nc_u32 v17, 0+2*1536, v17
    v_xor_b32 v18, 2*3, v23
    v_lshlrev_b32 v18, 4, v18
    v_add_nc_u32 v18, 0+3*1536, v18
    v_add_nc_u32 v23, v5, v1
    v_xor_b32 v19, 2*0, v23
    v_lshlrev_b32 v19, 4, v19
    v_add_nc_u32 v19, 6144+0*1536, v19
    v_xor_b32 v20, 2*1, v23
    v_lshlrev_b32 v20, 4, v20
    v_add_nc_u32 v20, 6144+1*1536, v20
    v_xor_b32 v21, 2*2, v23
    v_lshlrev_b32 v21, 4, v21
    v_add_nc_u32 v21, 6144+2*1536, v21
    v_xor_b32 v22, 2*3, v23
    v_lshlrev_b32 v22, 4, v22
    v_add_nc_u32 v22, 6144+3*1536, v22
    v_mov_b32 v176, 0
    v_mov_b32 v177, 0
    v_mov_b32 v178, 0
    v_mov_b32 v179, 0
    v_mov_b32 v180, 0
    v_mov_b32 v181, 0
    v_mov_b32 v182, 0
    v_mov_b32 v183, 0
    v_mov_b32 v184, 0
    v_mov_b32 v185, 0
    v_mov_b32 v186, 0
    v_mov_b32 v187, 0
    v_mov_b32 v188, 0
    v_mov_b32 v189, 0
    v_mov_b32 v190, 0
    v_mov_b32 v191, 0
    v_mov_b32 v192, 0
    v_mov_b32 v193, 0
    v_mov_b32 v194, 0
    v_mov_b32 v195, 0
    v_mov_b32 v196, 0
    v_mov_b32 v197, 0
    v_mov_b32 v198, 0
    v_mov_b32 v199, 0
    v_mov_b32 v200, 0
    v_mov_b32 v201, 0
    v_mov_b32 v202, 0
    v_mov_b32 v203, 0
    v_mov_b32 v204, 0
    v_mov_b32 v205, 0
    v_mov_b32 v206, 0
    v_mov_b32 v207, 0
    v_mov_b32 v208, 0
    v_mov_b32 v209, 0
    v_mov_b32 v210, 0
    v_mov_b32 v211, 0
    v_mov_b32 v212, 0
    v_mov_b32 v213, 0
    v_mov_b32 v214, 0
    v_mov_b32 v215, 0
    v_mov_b32 v216, 0
    v_mov_b32 v217, 0
    v_mov_b32 v218, 0
    v_mov_b32 v219, 0
    v_mov_b32 v220, 0
    v_mov_b32 v221, 0
    v_mov_b32 v222, 0
    v_mov_b32 v223, 0
    v_mov_b32 v224, 0
    v_mov_b32 v225, 0
    v_mov_b32 v226, 0
    v_mov_b32 v227, 0
    v_mov_b32 v228, 0
    v_mov_b32 v229, 0
    v_mov_b32 v230, 0
    v_mov_b32 v231, 0
    v_mov_b32 v232, 0
    v_mov_b32 v233, 0
    v_mov_b32 v234, 0
    v_mov_b32 v235, 0
    v_mov_b32 v236, 0
    v_mov_b32 v237, 0
    v_mov_b32 v238, 0
    v_mov_b32 v239, 0
    v_mov_b32 v240, 0
    v_mov_b32 v241, 0
    v_mov_b32 v242, 0
    v_mov_b32 v243, 0
    v_mov_b32 v244, 0
    v_mov_b32 v245, 0
    v_mov_b32 v246, 0
    v_mov_b32 v247, 0
    s_mov_b32 s19, s18
    s_lshl_b32 s21, s20, 6
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[32:35], v8, s[22:23]
    global_load_b128 v[36:39], v9, s[22:23]
    global_load_b128 v[40:43], v10, s[22:23]
    s_lshl_b32 s21, s20, 6
    s_add_u32 s24, s6, s21
    s_addc_u32 s25, s7, 0
    global_load_b128 v[56:59], v11, s[24:25]
    global_load_b128 v[60:63], v12, s[24:25]
    global_load_b128 v[64:67], v13, s[24:25]
    s_cmp_gt_u32 s18, 1
    s_cbranch_scc0 .Lpro_t15
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_lshl_b32 s21, s20, 6
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[44:47], v8, s[22:23]
    global_load_b128 v[48:51], v9, s[22:23]
    global_load_b128 v[52:55], v10, s[22:23]
    s_waitcnt vmcnt(6)
    ds_store_b128 v14, v[32:35] offset:0
    ds_store_b128 v14, v[36:39] offset:512
    ds_store_b128 v14, v[40:43] offset:1024
    s_lshl_b32 s21, s20, 6
    s_add_u32 s24, s6, s21
    s_addc_u32 s25, s7, 0
    global_load_b128 v[68:71], v11, s[24:25]
    global_load_b128 v[72:75], v12, s[24:25]
    global_load_b128 v[76:79], v13, s[24:25]
    s_waitcnt vmcnt(6)
    ds_store_b128 v26, v[56:59] offset:0
    ds_store_b128 v26, v[60:63] offset:512
    ds_store_b128 v26, v[64:67] offset:1024
    s_cmp_gt_u32 s18, 2
    s_cbranch_scc0 .Lpro_t25
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_waitcnt lgkmcnt(3)
    s_lshl_b32 s21, s20, 6
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[32:35], v8, s[22:23]
    global_load_b128 v[36:39], v9, s[22:23]
    global_load_b128 v[40:43], v10, s[22:23]
    s_waitcnt vmcnt(6)
    ds_store_b128 v14, v[44:47] offset:12288
    ds_store_b128 v14, v[48:51] offset:12800
    ds_store_b128 v14, v[52:55] offset:13312
    s_waitcnt lgkmcnt(3)
    s_lshl_b32 s21, s20, 6
    s_add_u32 s24, s6, s21
    s_addc_u32 s25, s7, 0
    global_load_b128 v[56:59], v11, s[24:25]
    global_load_b128 v[60:63], v12, s[24:25]
    global_load_b128 v[64:67], v13, s[24:25]
    s_waitcnt vmcnt(6)
    ds_store_b128 v26, v[68:71] offset:12288
    ds_store_b128 v26, v[72:75] offset:12800
    ds_store_b128 v26, v[76:79] offset:13312
    s_branch .Lpro_pub5
.Lpro_t25:
    s_waitcnt vmcnt(3)
    ds_store_b128 v14, v[44:47] offset:12288
    ds_store_b128 v14, v[48:51] offset:12800
    ds_store_b128 v14, v[52:55] offset:13312
    s_waitcnt vmcnt(0)
    ds_store_b128 v26, v[68:71] offset:12288
    ds_store_b128 v26, v[72:75] offset:12800
    ds_store_b128 v26, v[76:79] offset:13312
    s_branch .Lpro_pub5
.Lpro_t15:
    s_waitcnt vmcnt(3)
    ds_store_b128 v14, v[32:35] offset:0
    ds_store_b128 v14, v[36:39] offset:512
    ds_store_b128 v14, v[40:43] offset:1024
    s_waitcnt vmcnt(0)
    ds_store_b128 v26, v[56:59] offset:0
    ds_store_b128 v26, v[60:63] offset:512
    ds_store_b128 v26, v[64:67] offset:1024
.Lpro_pub5:
    s_waitcnt lgkmcnt(0)
    s_barrier
    ds_load_b128 v[80:83], v15 offset:0
    ds_load_b128 v[84:87], v16 offset:0
    ds_load_b128 v[88:91], v15 offset:256
    ds_load_b128 v[92:95], v16 offset:256
    ds_load_b128 v[96:99], v15 offset:512
    ds_load_b128 v[100:103], v16 offset:512
    ds_load_b128 v[104:107], v19 offset:0
    ds_load_b128 v[108:111], v20 offset:0
    ds_load_b128 v[112:115], v19 offset:256
    ds_load_b128 v[116:119], v20 offset:256
    ds_load_b128 v[120:123], v19 offset:512
    ds_load_b128 v[124:127], v20 offset:512
.Lquad129:
    s_waitcnt lgkmcnt(0)
    ds_load_b128 v[128:131], v17 offset:0
    ds_load_b128 v[132:135], v18 offset:0
    ds_load_b128 v[136:139], v17 offset:256
    ds_load_b128 v[140:143], v18 offset:256
    ds_load_b128 v[144:147], v17 offset:512
    ds_load_b128 v[148:151], v18 offset:512
    ds_load_b128 v[152:155], v21 offset:0
    ds_load_b128 v[156:159], v22 offset:0
    ds_load_b128 v[160:163], v21 offset:256
    ds_load_b128 v[164:167], v22 offset:256
    ds_load_b128 v[168:171], v21 offset:512
    ds_load_b128 v[172:175], v22 offset:512
    v_wmma_f32_16x16x16_f16 v[176:183], v[80:87], v[104:111], v[176:183]
    v_wmma_f32_16x16x16_f16 v[184:191], v[80:87], v[112:119], v[184:191]
    v_wmma_f32_16x16x16_f16 v[192:199], v[80:87], v[120:127], v[192:199]
    v_wmma_f32_16x16x16_f16 v[200:207], v[88:95], v[104:111], v[200:207]
    v_wmma_f32_16x16x16_f16 v[208:215], v[88:95], v[112:119], v[208:215]
    v_wmma_f32_16x16x16_f16 v[216:223], v[88:95], v[120:127], v[216:223]
    s_cmp_gt_u32 s19, 3
    s_cbranch_scc1 .Lsteady130
    s_cmp_gt_u32 s19, 2
    s_cbranch_scc0 .Lcomp0130
    s_waitcnt vmcnt(3)
    ds_store_b128 v14, v[32:35] offset:24576
    ds_store_b128 v14, v[36:39] offset:25088
    ds_store_b128 v14, v[40:43] offset:25600
    s_waitcnt vmcnt(0)
    ds_store_b128 v26, v[56:59] offset:24576
    ds_store_b128 v26, v[60:63] offset:25088
    ds_store_b128 v26, v[64:67] offset:25600
    s_branch .Lcomp0130
.Lsteady130:
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_lshl_b32 s21, s20, 6
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[44:47], v8, s[22:23]
    global_load_b128 v[48:51], v9, s[22:23]
    global_load_b128 v[52:55], v10, s[22:23]
    s_waitcnt vmcnt(6)
    ds_store_b128 v14, v[32:35] offset:24576
    ds_store_b128 v14, v[36:39] offset:25088
    ds_store_b128 v14, v[40:43] offset:25600
    s_lshl_b32 s21, s20, 6
    s_add_u32 s24, s6, s21
    s_addc_u32 s25, s7, 0
    global_load_b128 v[68:71], v11, s[24:25]
    global_load_b128 v[72:75], v12, s[24:25]
    global_load_b128 v[76:79], v13, s[24:25]
    s_waitcnt vmcnt(6)
    ds_store_b128 v26, v[56:59] offset:24576
    ds_store_b128 v26, v[60:63] offset:25088
    ds_store_b128 v26, v[64:67] offset:25600
.Lcomp0130:
    v_wmma_f32_16x16x16_f16 v[224:231], v[96:103], v[104:111], v[224:231]
    v_wmma_f32_16x16x16_f16 v[232:239], v[96:103], v[112:119], v[232:239]
    v_wmma_f32_16x16x16_f16 v[240:247], v[96:103], v[120:127], v[240:247]
    s_waitcnt lgkmcnt(0)
    s_cmp_eq_u32 s19, 1
    s_cbranch_scc1 .Ltail130
    s_barrier
    ds_load_b128 v[104:107], v19 offset:12288
    ds_load_b128 v[108:111], v20 offset:12288
    ds_load_b128 v[112:115], v19 offset:12544
    ds_load_b128 v[116:119], v20 offset:12544
    ds_load_b128 v[120:123], v19 offset:12800
    ds_load_b128 v[124:127], v20 offset:12800
    ds_load_b128 v[80:83], v15 offset:12288
    ds_load_b128 v[84:87], v16 offset:12288
    ds_load_b128 v[88:91], v15 offset:12544
    ds_load_b128 v[92:95], v16 offset:12544
    ds_load_b128 v[96:99], v15 offset:12800
    ds_load_b128 v[100:103], v16 offset:12800
    v_wmma_f32_16x16x16_f16 v[176:183], v[128:135], v[152:159], v[176:183]
    v_wmma_f32_16x16x16_f16 v[184:191], v[128:135], v[160:167], v[184:191]
    v_wmma_f32_16x16x16_f16 v[192:199], v[128:135], v[168:175], v[192:199]
    v_wmma_f32_16x16x16_f16 v[200:207], v[136:143], v[152:159], v[200:207]
    v_wmma_f32_16x16x16_f16 v[208:215], v[136:143], v[160:167], v[208:215]
    v_wmma_f32_16x16x16_f16 v[216:223], v[136:143], v[168:175], v[216:223]
    v_wmma_f32_16x16x16_f16 v[224:231], v[144:151], v[152:159], v[224:231]
    v_wmma_f32_16x16x16_f16 v[232:239], v[144:151], v[160:167], v[232:239]
    v_wmma_f32_16x16x16_f16 v[240:247], v[144:151], v[168:175], v[240:247]
    s_sub_u32 s19, s19, 1
    s_branch .Lstep_next130
.Ltail130:
    v_wmma_f32_16x16x16_f16 v[176:183], v[128:135], v[152:159], v[176:183]
    v_wmma_f32_16x16x16_f16 v[200:207], v[136:143], v[152:159], v[200:207]
    v_wmma_f32_16x16x16_f16 v[224:231], v[144:151], v[152:159], v[224:231]
    v_wmma_f32_16x16x16_f16 v[184:191], v[128:135], v[160:167], v[184:191]
    v_wmma_f32_16x16x16_f16 v[208:215], v[136:143], v[160:167], v[208:215]
    v_wmma_f32_16x16x16_f16 v[232:239], v[144:151], v[160:167], v[232:239]
    v_wmma_f32_16x16x16_f16 v[192:199], v[128:135], v[168:175], v[192:199]
    v_wmma_f32_16x16x16_f16 v[216:223], v[136:143], v[168:175], v[216:223]
    v_wmma_f32_16x16x16_f16 v[240:247], v[144:151], v[168:175], v[240:247]
    s_branch .Ldone129
.Lstep_next130:
    s_waitcnt lgkmcnt(0)
    ds_load_b128 v[128:131], v17 offset:12288
    ds_load_b128 v[132:135], v18 offset:12288
    ds_load_b128 v[136:139], v17 offset:12544
    ds_load_b128 v[140:143], v18 offset:12544
    ds_load_b128 v[144:147], v17 offset:12800
    ds_load_b128 v[148:151], v18 offset:12800
    ds_load_b128 v[152:155], v21 offset:12288
    ds_load_b128 v[156:159], v22 offset:12288
    ds_load_b128 v[160:163], v21 offset:12544
    ds_load_b128 v[164:167], v22 offset:12544
    ds_load_b128 v[168:171], v21 offset:12800
    ds_load_b128 v[172:175], v22 offset:12800
    v_wmma_f32_16x16x16_f16 v[176:183], v[80:87], v[104:111], v[176:183]
    v_wmma_f32_16x16x16_f16 v[184:191], v[80:87], v[112:119], v[184:191]
    v_wmma_f32_16x16x16_f16 v[192:199], v[80:87], v[120:127], v[192:199]
    v_wmma_f32_16x16x16_f16 v[200:207], v[88:95], v[104:111], v[200:207]
    v_wmma_f32_16x16x16_f16 v[208:215], v[88:95], v[112:119], v[208:215]
    v_wmma_f32_16x16x16_f16 v[216:223], v[88:95], v[120:127], v[216:223]
    s_cmp_gt_u32 s19, 3
    s_cbranch_scc1 .Lsteady215
    s_cmp_gt_u32 s19, 2
    s_cbranch_scc0 .Lcomp0215
    s_waitcnt vmcnt(3)
    ds_store_b128 v14, v[44:47] offset:36864
    ds_store_b128 v14, v[48:51] offset:37376
    ds_store_b128 v14, v[52:55] offset:37888
    s_waitcnt vmcnt(0)
    ds_store_b128 v26, v[68:71] offset:36864
    ds_store_b128 v26, v[72:75] offset:37376
    ds_store_b128 v26, v[76:79] offset:37888
    s_branch .Lcomp0215
.Lsteady215:
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_lshl_b32 s21, s20, 6
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[32:35], v8, s[22:23]
    global_load_b128 v[36:39], v9, s[22:23]
    global_load_b128 v[40:43], v10, s[22:23]
    s_waitcnt vmcnt(6)
    ds_store_b128 v14, v[44:47] offset:36864
    ds_store_b128 v14, v[48:51] offset:37376
    ds_store_b128 v14, v[52:55] offset:37888
    s_lshl_b32 s21, s20, 6
    s_add_u32 s24, s6, s21
    s_addc_u32 s25, s7, 0
    global_load_b128 v[56:59], v11, s[24:25]
    global_load_b128 v[60:63], v12, s[24:25]
    global_load_b128 v[64:67], v13, s[24:25]
    s_waitcnt vmcnt(6)
    ds_store_b128 v26, v[68:71] offset:36864
    ds_store_b128 v26, v[72:75] offset:37376
    ds_store_b128 v26, v[76:79] offset:37888
.Lcomp0215:
    v_wmma_f32_16x16x16_f16 v[224:231], v[96:103], v[104:111], v[224:231]
    v_wmma_f32_16x16x16_f16 v[232:239], v[96:103], v[112:119], v[232:239]
    v_wmma_f32_16x16x16_f16 v[240:247], v[96:103], v[120:127], v[240:247]
    s_waitcnt lgkmcnt(0)
    s_cmp_eq_u32 s19, 1
    s_cbranch_scc1 .Ltail215
    s_barrier
    ds_load_b128 v[104:107], v19 offset:24576
    ds_load_b128 v[108:111], v20 offset:24576
    ds_load_b128 v[112:115], v19 offset:24832
    ds_load_b128 v[116:119], v20 offset:24832
    ds_load_b128 v[120:123], v19 offset:25088
    ds_load_b128 v[124:127], v20 offset:25088
    ds_load_b128 v[80:83], v15 offset:24576
    ds_load_b128 v[84:87], v16 offset:24576
    ds_load_b128 v[88:91], v15 offset:24832
    ds_load_b128 v[92:95], v16 offset:24832
    ds_load_b128 v[96:99], v15 offset:25088
    ds_load_b128 v[100:103], v16 offset:25088
    v_wmma_f32_16x16x16_f16 v[176:183], v[128:135], v[152:159], v[176:183]
    v_wmma_f32_16x16x16_f16 v[184:191], v[128:135], v[160:167], v[184:191]
    v_wmma_f32_16x16x16_f16 v[192:199], v[128:135], v[168:175], v[192:199]
    v_wmma_f32_16x16x16_f16 v[200:207], v[136:143], v[152:159], v[200:207]
    v_wmma_f32_16x16x16_f16 v[208:215], v[136:143], v[160:167], v[208:215]
    v_wmma_f32_16x16x16_f16 v[216:223], v[136:143], v[168:175], v[216:223]
    v_wmma_f32_16x16x16_f16 v[224:231], v[144:151], v[152:159], v[224:231]
    v_wmma_f32_16x16x16_f16 v[232:239], v[144:151], v[160:167], v[232:239]
    v_wmma_f32_16x16x16_f16 v[240:247], v[144:151], v[168:175], v[240:247]
    s_sub_u32 s19, s19, 1
    s_branch .Lstep_next215
.Ltail215:
    v_wmma_f32_16x16x16_f16 v[176:183], v[128:135], v[152:159], v[176:183]
    v_wmma_f32_16x16x16_f16 v[200:207], v[136:143], v[152:159], v[200:207]
    v_wmma_f32_16x16x16_f16 v[224:231], v[144:151], v[152:159], v[224:231]
    v_wmma_f32_16x16x16_f16 v[184:191], v[128:135], v[160:167], v[184:191]
    v_wmma_f32_16x16x16_f16 v[208:215], v[136:143], v[160:167], v[208:215]
    v_wmma_f32_16x16x16_f16 v[232:239], v[144:151], v[160:167], v[232:239]
    v_wmma_f32_16x16x16_f16 v[192:199], v[128:135], v[168:175], v[192:199]
    v_wmma_f32_16x16x16_f16 v[216:223], v[136:143], v[168:175], v[216:223]
    v_wmma_f32_16x16x16_f16 v[240:247], v[144:151], v[168:175], v[240:247]
    s_branch .Ldone129
.Lstep_next215:
    s_waitcnt lgkmcnt(0)
    ds_load_b128 v[128:131], v17 offset:24576
    ds_load_b128 v[132:135], v18 offset:24576
    ds_load_b128 v[136:139], v17 offset:24832
    ds_load_b128 v[140:143], v18 offset:24832
    ds_load_b128 v[144:147], v17 offset:25088
    ds_load_b128 v[148:151], v18 offset:25088
    ds_load_b128 v[152:155], v21 offset:24576
    ds_load_b128 v[156:159], v22 offset:24576
    ds_load_b128 v[160:163], v21 offset:24832
    ds_load_b128 v[164:167], v22 offset:24832
    ds_load_b128 v[168:171], v21 offset:25088
    ds_load_b128 v[172:175], v22 offset:25088
    v_wmma_f32_16x16x16_f16 v[176:183], v[80:87], v[104:111], v[176:183]
    v_wmma_f32_16x16x16_f16 v[184:191], v[80:87], v[112:119], v[184:191]
    v_wmma_f32_16x16x16_f16 v[192:199], v[80:87], v[120:127], v[192:199]
    v_wmma_f32_16x16x16_f16 v[200:207], v[88:95], v[104:111], v[200:207]
    v_wmma_f32_16x16x16_f16 v[208:215], v[88:95], v[112:119], v[208:215]
    v_wmma_f32_16x16x16_f16 v[216:223], v[88:95], v[120:127], v[216:223]
    s_cmp_gt_u32 s19, 3
    s_cbranch_scc1 .Lsteady300
    s_cmp_gt_u32 s19, 2
    s_cbranch_scc0 .Lcomp0300
    s_waitcnt vmcnt(3)
    ds_store_b128 v14, v[32:35] offset:0
    ds_store_b128 v14, v[36:39] offset:512
    ds_store_b128 v14, v[40:43] offset:1024
    s_waitcnt vmcnt(0)
    ds_store_b128 v26, v[56:59] offset:0
    ds_store_b128 v26, v[60:63] offset:512
    ds_store_b128 v26, v[64:67] offset:1024
    s_branch .Lcomp0300
.Lsteady300:
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_lshl_b32 s21, s20, 6
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[44:47], v8, s[22:23]
    global_load_b128 v[48:51], v9, s[22:23]
    global_load_b128 v[52:55], v10, s[22:23]
    s_waitcnt vmcnt(6)
    ds_store_b128 v14, v[32:35] offset:0
    ds_store_b128 v14, v[36:39] offset:512
    ds_store_b128 v14, v[40:43] offset:1024
    s_lshl_b32 s21, s20, 6
    s_add_u32 s24, s6, s21
    s_addc_u32 s25, s7, 0
    global_load_b128 v[68:71], v11, s[24:25]
    global_load_b128 v[72:75], v12, s[24:25]
    global_load_b128 v[76:79], v13, s[24:25]
    s_waitcnt vmcnt(6)
    ds_store_b128 v26, v[56:59] offset:0
    ds_store_b128 v26, v[60:63] offset:512
    ds_store_b128 v26, v[64:67] offset:1024
.Lcomp0300:
    v_wmma_f32_16x16x16_f16 v[224:231], v[96:103], v[104:111], v[224:231]
    v_wmma_f32_16x16x16_f16 v[232:239], v[96:103], v[112:119], v[232:239]
    v_wmma_f32_16x16x16_f16 v[240:247], v[96:103], v[120:127], v[240:247]
    s_waitcnt lgkmcnt(0)
    s_cmp_eq_u32 s19, 1
    s_cbranch_scc1 .Ltail300
    s_barrier
    ds_load_b128 v[104:107], v19 offset:36864
    ds_load_b128 v[108:111], v20 offset:36864
    ds_load_b128 v[112:115], v19 offset:37120
    ds_load_b128 v[116:119], v20 offset:37120
    ds_load_b128 v[120:123], v19 offset:37376
    ds_load_b128 v[124:127], v20 offset:37376
    ds_load_b128 v[80:83], v15 offset:36864
    ds_load_b128 v[84:87], v16 offset:36864
    ds_load_b128 v[88:91], v15 offset:37120
    ds_load_b128 v[92:95], v16 offset:37120
    ds_load_b128 v[96:99], v15 offset:37376
    ds_load_b128 v[100:103], v16 offset:37376
    v_wmma_f32_16x16x16_f16 v[176:183], v[128:135], v[152:159], v[176:183]
    v_wmma_f32_16x16x16_f16 v[184:191], v[128:135], v[160:167], v[184:191]
    v_wmma_f32_16x16x16_f16 v[192:199], v[128:135], v[168:175], v[192:199]
    v_wmma_f32_16x16x16_f16 v[200:207], v[136:143], v[152:159], v[200:207]
    v_wmma_f32_16x16x16_f16 v[208:215], v[136:143], v[160:167], v[208:215]
    v_wmma_f32_16x16x16_f16 v[216:223], v[136:143], v[168:175], v[216:223]
    v_wmma_f32_16x16x16_f16 v[224:231], v[144:151], v[152:159], v[224:231]
    v_wmma_f32_16x16x16_f16 v[232:239], v[144:151], v[160:167], v[232:239]
    v_wmma_f32_16x16x16_f16 v[240:247], v[144:151], v[168:175], v[240:247]
    s_sub_u32 s19, s19, 1
    s_branch .Lstep_next300
.Ltail300:
    v_wmma_f32_16x16x16_f16 v[176:183], v[128:135], v[152:159], v[176:183]
    v_wmma_f32_16x16x16_f16 v[200:207], v[136:143], v[152:159], v[200:207]
    v_wmma_f32_16x16x16_f16 v[224:231], v[144:151], v[152:159], v[224:231]
    v_wmma_f32_16x16x16_f16 v[184:191], v[128:135], v[160:167], v[184:191]
    v_wmma_f32_16x16x16_f16 v[208:215], v[136:143], v[160:167], v[208:215]
    v_wmma_f32_16x16x16_f16 v[232:239], v[144:151], v[160:167], v[232:239]
    v_wmma_f32_16x16x16_f16 v[192:199], v[128:135], v[168:175], v[192:199]
    v_wmma_f32_16x16x16_f16 v[216:223], v[136:143], v[168:175], v[216:223]
    v_wmma_f32_16x16x16_f16 v[240:247], v[144:151], v[168:175], v[240:247]
    s_branch .Ldone129
.Lstep_next300:
    s_waitcnt lgkmcnt(0)
    ds_load_b128 v[128:131], v17 offset:36864
    ds_load_b128 v[132:135], v18 offset:36864
    ds_load_b128 v[136:139], v17 offset:37120
    ds_load_b128 v[140:143], v18 offset:37120
    ds_load_b128 v[144:147], v17 offset:37376
    ds_load_b128 v[148:151], v18 offset:37376
    ds_load_b128 v[152:155], v21 offset:36864
    ds_load_b128 v[156:159], v22 offset:36864
    ds_load_b128 v[160:163], v21 offset:37120
    ds_load_b128 v[164:167], v22 offset:37120
    ds_load_b128 v[168:171], v21 offset:37376
    ds_load_b128 v[172:175], v22 offset:37376
    v_wmma_f32_16x16x16_f16 v[176:183], v[80:87], v[104:111], v[176:183]
    v_wmma_f32_16x16x16_f16 v[184:191], v[80:87], v[112:119], v[184:191]
    v_wmma_f32_16x16x16_f16 v[192:199], v[80:87], v[120:127], v[192:199]
    v_wmma_f32_16x16x16_f16 v[200:207], v[88:95], v[104:111], v[200:207]
    v_wmma_f32_16x16x16_f16 v[208:215], v[88:95], v[112:119], v[208:215]
    v_wmma_f32_16x16x16_f16 v[216:223], v[88:95], v[120:127], v[216:223]
    s_cmp_gt_u32 s19, 3
    s_cbranch_scc1 .Lsteady385
    s_cmp_gt_u32 s19, 2
    s_cbranch_scc0 .Lcomp0385
    s_waitcnt vmcnt(3)
    ds_store_b128 v14, v[44:47] offset:12288
    ds_store_b128 v14, v[48:51] offset:12800
    ds_store_b128 v14, v[52:55] offset:13312
    s_waitcnt vmcnt(0)
    ds_store_b128 v26, v[68:71] offset:12288
    ds_store_b128 v26, v[72:75] offset:12800
    ds_store_b128 v26, v[76:79] offset:13312
    s_branch .Lcomp0385
.Lsteady385:
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_lshl_b32 s21, s20, 6
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[32:35], v8, s[22:23]
    global_load_b128 v[36:39], v9, s[22:23]
    global_load_b128 v[40:43], v10, s[22:23]
    s_waitcnt vmcnt(6)
    ds_store_b128 v14, v[44:47] offset:12288
    ds_store_b128 v14, v[48:51] offset:12800
    ds_store_b128 v14, v[52:55] offset:13312
    s_lshl_b32 s21, s20, 6
    s_add_u32 s24, s6, s21
    s_addc_u32 s25, s7, 0
    global_load_b128 v[56:59], v11, s[24:25]
    global_load_b128 v[60:63], v12, s[24:25]
    global_load_b128 v[64:67], v13, s[24:25]
    s_waitcnt vmcnt(6)
    ds_store_b128 v26, v[68:71] offset:12288
    ds_store_b128 v26, v[72:75] offset:12800
    ds_store_b128 v26, v[76:79] offset:13312
.Lcomp0385:
    v_wmma_f32_16x16x16_f16 v[224:231], v[96:103], v[104:111], v[224:231]
    v_wmma_f32_16x16x16_f16 v[232:239], v[96:103], v[112:119], v[232:239]
    v_wmma_f32_16x16x16_f16 v[240:247], v[96:103], v[120:127], v[240:247]
    s_waitcnt lgkmcnt(0)
    s_cmp_eq_u32 s19, 1
    s_cbranch_scc1 .Ltail385
    s_barrier
    ds_load_b128 v[104:107], v19 offset:0
    ds_load_b128 v[108:111], v20 offset:0
    ds_load_b128 v[112:115], v19 offset:256
    ds_load_b128 v[116:119], v20 offset:256
    ds_load_b128 v[120:123], v19 offset:512
    ds_load_b128 v[124:127], v20 offset:512
    ds_load_b128 v[80:83], v15 offset:0
    ds_load_b128 v[84:87], v16 offset:0
    ds_load_b128 v[88:91], v15 offset:256
    ds_load_b128 v[92:95], v16 offset:256
    ds_load_b128 v[96:99], v15 offset:512
    ds_load_b128 v[100:103], v16 offset:512
    v_wmma_f32_16x16x16_f16 v[176:183], v[128:135], v[152:159], v[176:183]
    v_wmma_f32_16x16x16_f16 v[184:191], v[128:135], v[160:167], v[184:191]
    v_wmma_f32_16x16x16_f16 v[192:199], v[128:135], v[168:175], v[192:199]
    v_wmma_f32_16x16x16_f16 v[200:207], v[136:143], v[152:159], v[200:207]
    v_wmma_f32_16x16x16_f16 v[208:215], v[136:143], v[160:167], v[208:215]
    v_wmma_f32_16x16x16_f16 v[216:223], v[136:143], v[168:175], v[216:223]
    v_wmma_f32_16x16x16_f16 v[224:231], v[144:151], v[152:159], v[224:231]
    v_wmma_f32_16x16x16_f16 v[232:239], v[144:151], v[160:167], v[232:239]
    v_wmma_f32_16x16x16_f16 v[240:247], v[144:151], v[168:175], v[240:247]
    s_sub_u32 s19, s19, 1
    s_branch .Lstep_next385
.Ltail385:
    v_wmma_f32_16x16x16_f16 v[176:183], v[128:135], v[152:159], v[176:183]
    v_wmma_f32_16x16x16_f16 v[200:207], v[136:143], v[152:159], v[200:207]
    v_wmma_f32_16x16x16_f16 v[224:231], v[144:151], v[152:159], v[224:231]
    v_wmma_f32_16x16x16_f16 v[184:191], v[128:135], v[160:167], v[184:191]
    v_wmma_f32_16x16x16_f16 v[208:215], v[136:143], v[160:167], v[208:215]
    v_wmma_f32_16x16x16_f16 v[232:239], v[144:151], v[160:167], v[232:239]
    v_wmma_f32_16x16x16_f16 v[192:199], v[128:135], v[168:175], v[192:199]
    v_wmma_f32_16x16x16_f16 v[216:223], v[136:143], v[168:175], v[216:223]
    v_wmma_f32_16x16x16_f16 v[240:247], v[144:151], v[168:175], v[240:247]
    s_branch .Ldone129
.Lstep_next385:
    s_branch .Lquad129
.Ldone129:
    v_add_nc_u32 v23, s16, v4
    v_add_nc_u32 v23, v23, v2
    v_mul_lo_u32 v23, s15, v23
    v_add_nc_u32 v24, s17, v5
    v_add_nc_u32 v24, v24, v1
    v_add_nc_u32 v25, v23, v24
    v_lshlrev_b32 v25, 2, v25
    s_lshl_b32 s31, s15, 3
    global_store_b32 v25, v176, s[8:9] offset:0
    global_store_b32 v25, v184, s[8:9] offset:64
    global_store_b32 v25, v192, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v177, s[8:9] offset:0
    global_store_b32 v25, v185, s[8:9] offset:64
    global_store_b32 v25, v193, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v178, s[8:9] offset:0
    global_store_b32 v25, v186, s[8:9] offset:64
    global_store_b32 v25, v194, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v179, s[8:9] offset:0
    global_store_b32 v25, v187, s[8:9] offset:64
    global_store_b32 v25, v195, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v180, s[8:9] offset:0
    global_store_b32 v25, v188, s[8:9] offset:64
    global_store_b32 v25, v196, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v181, s[8:9] offset:0
    global_store_b32 v25, v189, s[8:9] offset:64
    global_store_b32 v25, v197, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v182, s[8:9] offset:0
    global_store_b32 v25, v190, s[8:9] offset:64
    global_store_b32 v25, v198, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v183, s[8:9] offset:0
    global_store_b32 v25, v191, s[8:9] offset:64
    global_store_b32 v25, v199, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v200, s[8:9] offset:0
    global_store_b32 v25, v208, s[8:9] offset:64
    global_store_b32 v25, v216, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v201, s[8:9] offset:0
    global_store_b32 v25, v209, s[8:9] offset:64
    global_store_b32 v25, v217, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v202, s[8:9] offset:0
    global_store_b32 v25, v210, s[8:9] offset:64
    global_store_b32 v25, v218, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v203, s[8:9] offset:0
    global_store_b32 v25, v211, s[8:9] offset:64
    global_store_b32 v25, v219, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v204, s[8:9] offset:0
    global_store_b32 v25, v212, s[8:9] offset:64
    global_store_b32 v25, v220, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v205, s[8:9] offset:0
    global_store_b32 v25, v213, s[8:9] offset:64
    global_store_b32 v25, v221, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v206, s[8:9] offset:0
    global_store_b32 v25, v214, s[8:9] offset:64
    global_store_b32 v25, v222, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v207, s[8:9] offset:0
    global_store_b32 v25, v215, s[8:9] offset:64
    global_store_b32 v25, v223, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v224, s[8:9] offset:0
    global_store_b32 v25, v232, s[8:9] offset:64
    global_store_b32 v25, v240, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v225, s[8:9] offset:0
    global_store_b32 v25, v233, s[8:9] offset:64
    global_store_b32 v25, v241, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v226, s[8:9] offset:0
    global_store_b32 v25, v234, s[8:9] offset:64
    global_store_b32 v25, v242, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v227, s[8:9] offset:0
    global_store_b32 v25, v235, s[8:9] offset:64
    global_store_b32 v25, v243, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v228, s[8:9] offset:0
    global_store_b32 v25, v236, s[8:9] offset:64
    global_store_b32 v25, v244, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v229, s[8:9] offset:0
    global_store_b32 v25, v237, s[8:9] offset:64
    global_store_b32 v25, v245, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v230, s[8:9] offset:0
    global_store_b32 v25, v238, s[8:9] offset:64
    global_store_b32 v25, v246, s[8:9] offset:128
    v_add_nc_u32 v25, s31, v25
    global_store_b32 v25, v231, s[8:9] offset:0
    global_store_b32 v25, v239, s[8:9] offset:64
    global_store_b32 v25, v247, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    s_endpgm
.Lend:
.size gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_4buff_auto_a61decf98a3fbba1, .Lend-gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_4buff_auto_a61decf98a3fbba1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_4buff_auto_a61decf98a3fbba1
.amdhsa_group_segment_fixed_size 49152
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 48
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 248
.amdhsa_next_free_sgpr 32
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
    .name: gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_4buff_auto_a61decf98a3fbba1
    .symbol: gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_4buff_auto_a61decf98a3fbba1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 48
    .group_segment_fixed_size: 49152
    .private_segment_fixed_size: 0
    .sgpr_count: 32
    .vgpr_count: 248
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [128, 1, 1]
    .max_flat_workgroup_size: 128
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
