.amdhsa_code_object_version 6
.text
.globl gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_2b767ef556129357
.type gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_2b767ef556129357,@function
.p2align 8
gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_2b767ef556129357:
    s_setreg_imm32_b32 hwreg(26, 0, 2), 2
    s_load_b32 s11, s[0:1], 24
    s_load_b128 s[4:7], s[0:1], 0
    s_load_b64  s[8:9], s[0:1], 16
    s_load_b32  s10, s[0:1], 28
    s_load_b128 s[12:15], s[0:1], 32
    s_waitcnt lgkmcnt(0)
    s_lshr_b32 s26, s10, 6
    s_mul_i32 s26, s26, 0x1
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
    s_mul_i32 s16, s16, 192
    s_mul_i32 s17, s17, 64
    s_lshr_b32 s18, s12, 4
    s_mul_i32 s18, s18, 0x1
    s_mov_b32 s19, s18
    s_mov_b32 s20, 0
    v_readfirstlane_b32 s3, v0
    v_lshrrev_b32 v1, 5, v0
    v_mul_lo_u32 v2, 8, v1
    v_lshrrev_b32 v2, 3, v2
    v_mul_lo_u32 v3, 1, v2
    v_sub_nc_u32 v3, v1, v3
    v_mul_lo_u32 v2, 48, v2
    v_mul_lo_u32 v3, 64, v3
    v_and_b32 v4, 15, v0
    v_add_nc_u32 v2, v2, v4
    v_add_nc_u32 v3, v3, v4
    v_add_nc_u32 v96, s16, v2
    v_add_nc_u32 v96, 0, v96
    v_mul_lo_u32 v96, s13, v96
    v_lshlrev_b32 v96, 1, v96
    v_add_nc_u32 v153, s16, v2
    v_add_nc_u32 v153, 16, v153
    v_mul_lo_u32 v153, s13, v153
    v_lshlrev_b32 v153, 1, v153
    v_add_nc_u32 v250, s16, v2
    v_add_nc_u32 v250, 32, v250
    v_mul_lo_u32 v250, s13, v250
    v_lshlrev_b32 v250, 1, v250
    v_xor_b32 v251, 0, v3
    v_lshlrev_b32 v251, 4, v251
    v_xor_b32 v252, 4, v3
    v_lshlrev_b32 v252, 4, v252
    v_add_nc_u32 v4, 0, v0
    v_mul_lo_u32 v5, 128, v4
    v_lshrrev_b32 v5, 8, v5
    v_mul_lo_u32 v6, 2, v5
    v_sub_nc_u32 v6, v4, v6
    v_add_nc_u32 v253, s17, v5
    v_mul_lo_u32 v253, s14, v253
    v_lshlrev_b32 v7, 4, v6
    v_lshl_add_u32 v253, v253, 1, v7
    v_mul_lo_u32 v7, 4, v6
    v_and_b32 v7, 7, v7
    v_xor_b32 v5, v5, v7
    v_mul_lo_u32 v6, 64, v6
    v_add_nc_u32 v254, v5, v6
    v_lshlrev_b32 v254, 4, v254
    v_mov_b32 v154, 0
    v_mov_b32 v155, 0
    v_mov_b32 v156, 0
    v_mov_b32 v157, 0
    v_mov_b32 v158, 0
    v_mov_b32 v159, 0
    v_mov_b32 v160, 0
    v_mov_b32 v161, 0
    v_mov_b32 v162, 0
    v_mov_b32 v163, 0
    v_mov_b32 v164, 0
    v_mov_b32 v165, 0
    v_mov_b32 v166, 0
    v_mov_b32 v167, 0
    v_mov_b32 v168, 0
    v_mov_b32 v169, 0
    v_mov_b32 v170, 0
    v_mov_b32 v171, 0
    v_mov_b32 v172, 0
    v_mov_b32 v173, 0
    v_mov_b32 v174, 0
    v_mov_b32 v175, 0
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
    v_mov_b32 v248, 0
    v_mov_b32 v249, 0
    s_cmp_gt_u32 s19, 0
    s_cselect_b32 s21, 0, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    s_waitcnt_depctr depctr_va_vdst(0)
    global_load_b128 v[129:132], v253, s[22:23]
    s_cmp_gt_u32 s19, 1
    s_cselect_b32 s21, 1, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    global_load_b128 v[133:136], v253, s[22:23]
    s_cmp_gt_u32 s19, 2
    s_cselect_b32 s21, 2, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    global_load_b128 v[137:140], v253, s[22:23]
    s_cmp_gt_u32 s19, 0
    s_cselect_b32 s21, 0, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[0:3], v96, s[22:23] offset:0
    global_load_b128 v[4:7], v96, s[22:23] offset:16
    global_load_b128 v[32:35], v153, s[22:23] offset:0
    global_load_b128 v[36:39], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    global_load_b128 v[141:144], v253, s[22:23]
    s_cmp_gt_u32 s19, 1
    s_cselect_b32 s21, 1, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[8:11], v96, s[22:23] offset:0
    global_load_b128 v[12:15], v96, s[22:23] offset:16
    global_load_b128 v[40:43], v153, s[22:23] offset:0
    global_load_b128 v[44:47], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 0
    s_cselect_b32 s21, 0, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[64:67], v250, s[22:23] offset:0
    global_load_b128 v[68:71], v250, s[22:23] offset:16
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    global_load_b128 v[145:148], v253, s[22:23]
    s_cmp_gt_u32 s19, 2
    s_cselect_b32 s21, 2, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[16:19], v96, s[22:23] offset:0
    global_load_b128 v[20:23], v96, s[22:23] offset:16
    global_load_b128 v[48:51], v153, s[22:23] offset:0
    global_load_b128 v[52:55], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 1
    s_cselect_b32 s21, 1, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[72:75], v250, s[22:23] offset:0
    global_load_b128 v[76:79], v250, s[22:23] offset:16
    s_cmp_gt_u32 s19, 5
    s_cselect_b32 s21, 5, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    global_load_b128 v[149:152], v253, s[22:23]
    s_waitcnt vmcnt(21)
    ds_store_b128 v254, v[129:132] offset:0
    s_waitcnt lgkmcnt(0)
    s_barrier
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[24:27], v96, s[22:23] offset:0
    global_load_b128 v[28:31], v96, s[22:23] offset:16
    global_load_b128 v[56:59], v153, s[22:23] offset:0
    global_load_b128 v[60:63], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 2
    s_cselect_b32 s21, 2, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[80:83], v250, s[22:23] offset:0
    global_load_b128 v[84:87], v250, s[22:23] offset:16
    s_cmp_eq_u32 s19, 1
    s_cbranch_scc1 .Ltail0
.Lperiod:
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    global_load_b128 v[129:132], v253, s[22:23]
    s_waitcnt vmcnt(15)
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[97:104], v[154:161]
    ds_store_b128 v254, v[133:136] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[32:39], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:768
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[218:225], v[64:71], v[97:104], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[32:39], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[0:7], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[32:39], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[0:7], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[32:39], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[64:71], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[0:3], v96, s[22:23] offset:0
    global_load_b128 v[4:7], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[32:35], v153, s[22:23] offset:0
    global_load_b128 v[36:39], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[64:71], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[88:91], v250, s[22:23] offset:0
    global_load_b128 v[92:95], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[64:71], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Ltail1
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    v_wmma_f32_16x16x16_f16 v[154:161], v[8:15], v[97:104], v[154:161]
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    ds_store_b128 v254, v[137:140] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    global_load_b128 v[133:136], v253, s[22:23]
    s_waitcnt vmcnt(15)
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[40:47], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:2816
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[125:128], v252 offset:3840
    v_wmma_f32_16x16x16_f16 v[218:225], v[72:79], v[97:104], v[218:225]
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[8:15], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[40:47], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[40:47], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[40:47], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[72:79], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[8:11], v96, s[22:23] offset:0
    global_load_b128 v[12:15], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[40:43], v153, s[22:23] offset:0
    global_load_b128 v[44:47], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[72:79], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[64:67], v250, s[22:23] offset:0
    global_load_b128 v[68:71], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[72:79], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Ltail2
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    v_wmma_f32_16x16x16_f16 v[154:161], v[16:23], v[97:104], v[154:161]
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    ds_store_b128 v254, v[141:144] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    global_load_b128 v[137:140], v253, s[22:23]
    s_waitcnt vmcnt(15)
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[48:55], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:768
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[218:225], v[80:87], v[97:104], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[16:23], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[48:55], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[16:23], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[48:55], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[16:23], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[48:55], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[80:87], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[16:19], v96, s[22:23] offset:0
    global_load_b128 v[20:23], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[48:51], v153, s[22:23] offset:0
    global_load_b128 v[52:55], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[80:87], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[72:75], v250, s[22:23] offset:0
    global_load_b128 v[76:79], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[80:87], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Ltail3
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    v_wmma_f32_16x16x16_f16 v[154:161], v[24:31], v[97:104], v[154:161]
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    ds_store_b128 v254, v[145:148] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    global_load_b128 v[141:144], v253, s[22:23]
    s_waitcnt vmcnt(15)
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[56:63], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:2816
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[218:225], v[88:95], v[97:104], v[218:225]
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[24:31], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[56:63], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[24:31], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[56:63], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[24:31], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[56:63], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[88:95], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[24:27], v96, s[22:23] offset:0
    global_load_b128 v[28:31], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[56:59], v153, s[22:23] offset:0
    global_load_b128 v[60:63], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[88:95], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[80:83], v250, s[22:23] offset:0
    global_load_b128 v[84:87], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[88:95], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Ltail4
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[97:104], v[154:161]
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    ds_store_b128 v254, v[149:152] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    global_load_b128 v[145:148], v253, s[22:23]
    s_waitcnt vmcnt(15)
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[32:39], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:768
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[218:225], v[64:71], v[97:104], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[32:39], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[0:7], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[32:39], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[0:7], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[32:39], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[64:71], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[0:3], v96, s[22:23] offset:0
    global_load_b128 v[4:7], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[32:35], v153, s[22:23] offset:0
    global_load_b128 v[36:39], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[64:71], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[88:91], v250, s[22:23] offset:0
    global_load_b128 v[92:95], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[64:71], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Ltail5
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    v_wmma_f32_16x16x16_f16 v[154:161], v[8:15], v[97:104], v[154:161]
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    ds_store_b128 v254, v[129:132] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    global_load_b128 v[149:152], v253, s[22:23]
    s_waitcnt vmcnt(15)
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[40:47], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:2816
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[218:225], v[72:79], v[97:104], v[218:225]
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[8:15], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[40:47], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[40:47], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[40:47], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[72:79], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[8:11], v96, s[22:23] offset:0
    global_load_b128 v[12:15], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[40:43], v153, s[22:23] offset:0
    global_load_b128 v[44:47], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[72:79], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[64:67], v250, s[22:23] offset:0
    global_load_b128 v[68:71], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[72:79], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Ltail6
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    v_wmma_f32_16x16x16_f16 v[154:161], v[16:23], v[97:104], v[154:161]
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    ds_store_b128 v254, v[133:136] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    global_load_b128 v[129:132], v253, s[22:23]
    s_waitcnt vmcnt(15)
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[48:55], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:768
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[218:225], v[80:87], v[97:104], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[16:23], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[48:55], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[16:23], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[48:55], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[16:23], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[48:55], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[80:87], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[16:19], v96, s[22:23] offset:0
    global_load_b128 v[20:23], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[48:51], v153, s[22:23] offset:0
    global_load_b128 v[52:55], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[80:87], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[72:75], v250, s[22:23] offset:0
    global_load_b128 v[76:79], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[80:87], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Ltail7
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    v_wmma_f32_16x16x16_f16 v[154:161], v[24:31], v[97:104], v[154:161]
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    ds_store_b128 v254, v[137:140] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    global_load_b128 v[133:136], v253, s[22:23]
    s_waitcnt vmcnt(15)
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[56:63], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:2816
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[218:225], v[88:95], v[97:104], v[218:225]
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[24:31], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[56:63], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[24:31], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[56:63], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[24:31], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[56:63], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[88:95], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[24:27], v96, s[22:23] offset:0
    global_load_b128 v[28:31], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[56:59], v153, s[22:23] offset:0
    global_load_b128 v[60:63], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[88:95], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[80:83], v250, s[22:23] offset:0
    global_load_b128 v[84:87], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[88:95], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Ltail8
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[97:104], v[154:161]
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    ds_store_b128 v254, v[141:144] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    global_load_b128 v[137:140], v253, s[22:23]
    s_waitcnt vmcnt(15)
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[32:39], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:768
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[218:225], v[64:71], v[97:104], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[32:39], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[0:7], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[32:39], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[0:7], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[32:39], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[64:71], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[0:3], v96, s[22:23] offset:0
    global_load_b128 v[4:7], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[32:35], v153, s[22:23] offset:0
    global_load_b128 v[36:39], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[64:71], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[88:91], v250, s[22:23] offset:0
    global_load_b128 v[92:95], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[64:71], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Ltail9
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    v_wmma_f32_16x16x16_f16 v[154:161], v[8:15], v[97:104], v[154:161]
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    ds_store_b128 v254, v[145:148] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    global_load_b128 v[141:144], v253, s[22:23]
    s_waitcnt vmcnt(15)
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[40:47], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:2816
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[218:225], v[72:79], v[97:104], v[218:225]
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[8:15], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[40:47], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[40:47], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[40:47], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[72:79], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[8:11], v96, s[22:23] offset:0
    global_load_b128 v[12:15], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[40:43], v153, s[22:23] offset:0
    global_load_b128 v[44:47], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[72:79], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[64:67], v250, s[22:23] offset:0
    global_load_b128 v[68:71], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[72:79], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Ltail10
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    v_wmma_f32_16x16x16_f16 v[154:161], v[16:23], v[97:104], v[154:161]
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    ds_store_b128 v254, v[149:152] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    global_load_b128 v[145:148], v253, s[22:23]
    s_waitcnt vmcnt(15)
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[48:55], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:768
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[218:225], v[80:87], v[97:104], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[16:23], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[48:55], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[16:23], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[48:55], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[16:23], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[48:55], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[80:87], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[16:19], v96, s[22:23] offset:0
    global_load_b128 v[20:23], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[48:51], v153, s[22:23] offset:0
    global_load_b128 v[52:55], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[80:87], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[72:75], v250, s[22:23] offset:0
    global_load_b128 v[76:79], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[80:87], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Ltail11
    s_waitcnt lgkmcnt(0)
    s_cmp_gt_u32 s19, 6
    s_cselect_b32 s21, 6, 0
    v_wmma_f32_16x16x16_f16 v[154:161], v[24:31], v[97:104], v[154:161]
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
    ds_store_b128 v254, v[129:132] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    global_load_b128 v[149:152], v253, s[22:23]
    s_waitcnt vmcnt(15)
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[186:193], v[56:63], v[97:104], v[186:193]
    ds_load_b128 v[121:124], v251 offset:2816
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[218:225], v[88:95], v[97:104], v[218:225]
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt lgkmcnt(4)
    v_wmma_f32_16x16x16_f16 v[162:169], v[24:31], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[56:63], v[105:112], v[194:201]
    s_waitcnt lgkmcnt(2)
    v_wmma_f32_16x16x16_f16 v[170:177], v[24:31], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[56:63], v[113:120], v[202:209]
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[178:185], v[24:31], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[56:63], v[121:128], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[226:233], v[88:95], v[105:112], v[226:233]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[24:27], v96, s[22:23] offset:0
    global_load_b128 v[28:31], v96, s[22:23] offset:16
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[56:59], v153, s[22:23] offset:0
    global_load_b128 v[60:63], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    v_wmma_f32_16x16x16_f16 v[234:241], v[88:95], v[113:120], v[234:241]
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    global_load_b128 v[80:83], v250, s[22:23] offset:0
    global_load_b128 v[84:87], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_gt_u32 s19, 1
    v_wmma_f32_16x16x16_f16 v[242:249], v[88:95], v[121:128], v[242:249]
    s_waitcnt_depctr depctr_va_vdst(1)
    s_cbranch_scc1 .Lperiod
.Ltail0:
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:768
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[32:39], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[64:71], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[32:39], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[64:71], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[0:7], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[32:39], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[64:71], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[0:7], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[32:39], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[64:71], v[121:128], v[242:249]
    s_branch .Lconsume
.Ltail1:
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:2816
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[8:15], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[40:47], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[72:79], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[8:15], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[40:47], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[72:79], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[40:47], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[72:79], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[40:47], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[72:79], v[121:128], v[242:249]
    s_branch .Lconsume
.Ltail2:
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:768
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[16:23], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[48:55], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[80:87], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[16:23], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[48:55], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[80:87], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[16:23], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[48:55], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[80:87], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[16:23], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[48:55], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[80:87], v[121:128], v[242:249]
    s_branch .Lconsume
.Ltail3:
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:2816
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[24:31], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[56:63], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[88:95], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[24:31], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[56:63], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[88:95], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[24:31], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[56:63], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[88:95], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[24:31], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[56:63], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[88:95], v[121:128], v[242:249]
    s_branch .Lconsume
.Ltail4:
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:768
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[32:39], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[64:71], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[32:39], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[64:71], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[0:7], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[32:39], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[64:71], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[0:7], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[32:39], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[64:71], v[121:128], v[242:249]
    s_branch .Lconsume
.Ltail5:
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:2816
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[8:15], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[40:47], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[72:79], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[8:15], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[40:47], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[72:79], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[40:47], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[72:79], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[40:47], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[72:79], v[121:128], v[242:249]
    s_branch .Lconsume
.Ltail6:
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:768
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[16:23], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[48:55], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[80:87], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[16:23], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[48:55], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[80:87], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[16:23], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[48:55], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[80:87], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[16:23], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[48:55], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[80:87], v[121:128], v[242:249]
    s_branch .Lconsume
.Ltail7:
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:2816
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[24:31], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[56:63], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[88:95], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[24:31], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[56:63], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[88:95], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[24:31], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[56:63], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[88:95], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[24:31], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[56:63], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[88:95], v[121:128], v[242:249]
    s_branch .Lconsume
.Ltail8:
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:768
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[32:39], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[64:71], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[32:39], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[64:71], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[0:7], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[32:39], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[64:71], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[0:7], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[32:39], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[64:71], v[121:128], v[242:249]
    s_branch .Lconsume
.Ltail9:
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:2816
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[8:15], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[40:47], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[72:79], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[8:15], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[40:47], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[72:79], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[40:47], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[72:79], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[40:47], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[72:79], v[121:128], v[242:249]
    s_branch .Lconsume
.Ltail10:
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:768
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[16:23], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[48:55], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[80:87], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[16:23], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[48:55], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[80:87], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[16:23], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[48:55], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[80:87], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[16:23], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[48:55], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[80:87], v[121:128], v[242:249]
    s_branch .Lconsume
.Ltail11:
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_load_b128 v[121:124], v251 offset:2816
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[154:161], v[24:31], v[97:104], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[56:63], v[97:104], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[88:95], v[97:104], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[24:31], v[105:112], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[56:63], v[105:112], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[88:95], v[105:112], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[24:31], v[113:120], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[56:63], v[113:120], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[88:95], v[113:120], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[24:31], v[121:128], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[56:63], v[121:128], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[88:95], v[121:128], v[242:249]
    s_branch .Lconsume
.Lconsume:
    s_waitcnt vmcnt(0) lgkmcnt(0)
    s_waitcnt_depctr depctr_va_vdst(0)
    v_mbcnt_lo_u32_b32 v0, -1, 0
    v_add_nc_u32 v0, s3, v0
    v_lshrrev_b32 v1, 5, v0
    v_mul_lo_u32 v2, 8, v1
    v_lshrrev_b32 v2, 3, v2
    v_mul_lo_u32 v3, 1, v2
    v_sub_nc_u32 v3, v1, v3
    v_mul_lo_u32 v2, 48, v2
    v_mul_lo_u32 v3, 64, v3
    v_and_b32 v4, 15, v0
    v_bfe_u32 v5, v0, 4, 1
    v_add_nc_u32 v2, s16, v2
    v_add_nc_u32 v2, v5, v2
    v_mul_lo_u32 v2, s15, v2
    v_add_nc_u32 v3, s17, v3
    v_add_nc_u32 v3, v4, v3
    v_add_nc_u32 v6, v2, v3
    v_lshlrev_b32 v6, 2, v6
    s_lshl_b32 s31, s15, 3
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v154, s[8:9] offset:0
    global_store_b32 v6, v162, s[8:9] offset:64
    global_store_b32 v6, v170, s[8:9] offset:128
    global_store_b32 v6, v178, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v155, s[8:9] offset:0
    global_store_b32 v6, v163, s[8:9] offset:64
    global_store_b32 v6, v171, s[8:9] offset:128
    global_store_b32 v6, v179, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v156, s[8:9] offset:0
    global_store_b32 v6, v164, s[8:9] offset:64
    global_store_b32 v6, v172, s[8:9] offset:128
    global_store_b32 v6, v180, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v157, s[8:9] offset:0
    global_store_b32 v6, v165, s[8:9] offset:64
    global_store_b32 v6, v173, s[8:9] offset:128
    global_store_b32 v6, v181, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v158, s[8:9] offset:0
    global_store_b32 v6, v166, s[8:9] offset:64
    global_store_b32 v6, v174, s[8:9] offset:128
    global_store_b32 v6, v182, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v159, s[8:9] offset:0
    global_store_b32 v6, v167, s[8:9] offset:64
    global_store_b32 v6, v175, s[8:9] offset:128
    global_store_b32 v6, v183, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v160, s[8:9] offset:0
    global_store_b32 v6, v168, s[8:9] offset:64
    global_store_b32 v6, v176, s[8:9] offset:128
    global_store_b32 v6, v184, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v161, s[8:9] offset:0
    global_store_b32 v6, v169, s[8:9] offset:64
    global_store_b32 v6, v177, s[8:9] offset:128
    global_store_b32 v6, v185, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v186, s[8:9] offset:0
    global_store_b32 v6, v194, s[8:9] offset:64
    global_store_b32 v6, v202, s[8:9] offset:128
    global_store_b32 v6, v210, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v187, s[8:9] offset:0
    global_store_b32 v6, v195, s[8:9] offset:64
    global_store_b32 v6, v203, s[8:9] offset:128
    global_store_b32 v6, v211, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v188, s[8:9] offset:0
    global_store_b32 v6, v196, s[8:9] offset:64
    global_store_b32 v6, v204, s[8:9] offset:128
    global_store_b32 v6, v212, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v189, s[8:9] offset:0
    global_store_b32 v6, v197, s[8:9] offset:64
    global_store_b32 v6, v205, s[8:9] offset:128
    global_store_b32 v6, v213, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v190, s[8:9] offset:0
    global_store_b32 v6, v198, s[8:9] offset:64
    global_store_b32 v6, v206, s[8:9] offset:128
    global_store_b32 v6, v214, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v191, s[8:9] offset:0
    global_store_b32 v6, v199, s[8:9] offset:64
    global_store_b32 v6, v207, s[8:9] offset:128
    global_store_b32 v6, v215, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v192, s[8:9] offset:0
    global_store_b32 v6, v200, s[8:9] offset:64
    global_store_b32 v6, v208, s[8:9] offset:128
    global_store_b32 v6, v216, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v193, s[8:9] offset:0
    global_store_b32 v6, v201, s[8:9] offset:64
    global_store_b32 v6, v209, s[8:9] offset:128
    global_store_b32 v6, v217, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v218, s[8:9] offset:0
    global_store_b32 v6, v226, s[8:9] offset:64
    global_store_b32 v6, v234, s[8:9] offset:128
    global_store_b32 v6, v242, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v219, s[8:9] offset:0
    global_store_b32 v6, v227, s[8:9] offset:64
    global_store_b32 v6, v235, s[8:9] offset:128
    global_store_b32 v6, v243, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v220, s[8:9] offset:0
    global_store_b32 v6, v228, s[8:9] offset:64
    global_store_b32 v6, v236, s[8:9] offset:128
    global_store_b32 v6, v244, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v221, s[8:9] offset:0
    global_store_b32 v6, v229, s[8:9] offset:64
    global_store_b32 v6, v237, s[8:9] offset:128
    global_store_b32 v6, v245, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v222, s[8:9] offset:0
    global_store_b32 v6, v230, s[8:9] offset:64
    global_store_b32 v6, v238, s[8:9] offset:128
    global_store_b32 v6, v246, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v223, s[8:9] offset:0
    global_store_b32 v6, v231, s[8:9] offset:64
    global_store_b32 v6, v239, s[8:9] offset:128
    global_store_b32 v6, v247, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v224, s[8:9] offset:0
    global_store_b32 v6, v232, s[8:9] offset:64
    global_store_b32 v6, v240, s[8:9] offset:128
    global_store_b32 v6, v248, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v225, s[8:9] offset:0
    global_store_b32 v6, v233, s[8:9] offset:64
    global_store_b32 v6, v241, s[8:9] offset:128
    global_store_b32 v6, v249, s[8:9] offset:192
    s_waitcnt_vscnt null, 0
    s_endpgm
.Lend:
.size gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_2b767ef556129357, .Lend-gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_2b767ef556129357
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_2b767ef556129357
.amdhsa_group_segment_fixed_size 4096
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 48
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 255
.amdhsa_next_free_sgpr 48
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
    .name: gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_2b767ef556129357
    .symbol: gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_2b767ef556129357.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 48
    .group_segment_fixed_size: 4096
    .private_segment_fixed_size: 0
    .sgpr_count: 48
    .vgpr_count: 255
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [128, 1, 1]
    .max_flat_workgroup_size: 128
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
