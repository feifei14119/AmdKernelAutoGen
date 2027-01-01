.amdhsa_code_object_version 6
.text
.globl gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c
.type gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c,@function
.p2align 8
gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c:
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
    v_and_b32 v7, 1, v5
    v_and_b32 v4, 15, v5
    v_lshrrev_b32 v4, 1, v4
    v_lshl_add_u32 v4, v7, 3, v4
    v_and_b32 v7, -16, v5
    v_add_nc_u32 v4, v4, v7
    v_add_nc_u32 v253, s17, v4
    v_mul_lo_u32 v253, s14, v253
    v_lshlrev_b32 v7, 4, v6
    v_lshl_add_u32 v253, v253, 1, v7
    v_mul_lo_u32 v7, 4, v6
    v_and_b32 v7, 7, v7
    v_xor_b32 v5, v5, v7
    v_mul_lo_u32 v6, 64, v6
    v_add_nc_u32 v254, v5, v6
    v_lshlrev_b32 v254, 4, v254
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
    s_waitcnt_depctr depctr_va_vdst(0)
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
    ds_store_b128 v254, v[133:136] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[0:7], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[32:39], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:768
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[64:71], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[0:7], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[32:39], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[0:7], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[32:39], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[0:7], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[32:39], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[64:71], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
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
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[64:71], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[88:91], v250, s[22:23] offset:0
    global_load_b128 v[92:95], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[64:71], v[242:249]
    s_cbranch_scc1 .Ltail1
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
    global_load_b128 v[133:136], v253, s[22:23]
    s_waitcnt vmcnt(15)
    ds_store_b128 v254, v[137:140] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[8:15], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[40:47], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:2816
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[72:79], v[218:225]
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[8:15], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[40:47], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[8:15], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[40:47], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[8:15], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[40:47], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[72:79], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[8:11], v96, s[22:23] offset:0
    global_load_b128 v[12:15], v96, s[22:23] offset:16
    global_load_b128 v[40:43], v153, s[22:23] offset:0
    global_load_b128 v[44:47], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[72:79], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[64:67], v250, s[22:23] offset:0
    global_load_b128 v[68:71], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[72:79], v[242:249]
    s_cbranch_scc1 .Ltail2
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
    global_load_b128 v[137:140], v253, s[22:23]
    s_waitcnt vmcnt(15)
    ds_store_b128 v254, v[141:144] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[16:23], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[48:55], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:768
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[80:87], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[16:23], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[48:55], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[16:23], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[48:55], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[16:23], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[48:55], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[80:87], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[16:19], v96, s[22:23] offset:0
    global_load_b128 v[20:23], v96, s[22:23] offset:16
    global_load_b128 v[48:51], v153, s[22:23] offset:0
    global_load_b128 v[52:55], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[80:87], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[72:75], v250, s[22:23] offset:0
    global_load_b128 v[76:79], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[80:87], v[242:249]
    s_cbranch_scc1 .Ltail3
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
    global_load_b128 v[141:144], v253, s[22:23]
    s_waitcnt vmcnt(15)
    ds_store_b128 v254, v[145:148] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[24:31], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[56:63], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:2816
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[88:95], v[218:225]
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[24:31], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[56:63], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[24:31], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[56:63], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[24:31], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[56:63], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[88:95], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[24:27], v96, s[22:23] offset:0
    global_load_b128 v[28:31], v96, s[22:23] offset:16
    global_load_b128 v[56:59], v153, s[22:23] offset:0
    global_load_b128 v[60:63], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[88:95], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[80:83], v250, s[22:23] offset:0
    global_load_b128 v[84:87], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[88:95], v[242:249]
    s_cbranch_scc1 .Ltail4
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
    global_load_b128 v[145:148], v253, s[22:23]
    s_waitcnt vmcnt(15)
    ds_store_b128 v254, v[149:152] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[0:7], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[32:39], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:768
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[64:71], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[0:7], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[32:39], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[0:7], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[32:39], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[0:7], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[32:39], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[64:71], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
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
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[64:71], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[88:91], v250, s[22:23] offset:0
    global_load_b128 v[92:95], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[64:71], v[242:249]
    s_cbranch_scc1 .Ltail5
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
    global_load_b128 v[149:152], v253, s[22:23]
    s_waitcnt vmcnt(15)
    ds_store_b128 v254, v[129:132] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[8:15], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[40:47], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:2816
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[72:79], v[218:225]
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[8:15], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[40:47], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[8:15], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[40:47], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[8:15], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[40:47], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[72:79], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[8:11], v96, s[22:23] offset:0
    global_load_b128 v[12:15], v96, s[22:23] offset:16
    global_load_b128 v[40:43], v153, s[22:23] offset:0
    global_load_b128 v[44:47], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[72:79], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[64:67], v250, s[22:23] offset:0
    global_load_b128 v[68:71], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[72:79], v[242:249]
    s_cbranch_scc1 .Ltail6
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
    ds_store_b128 v254, v[133:136] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[16:23], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[48:55], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:768
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[80:87], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[16:23], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[48:55], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[16:23], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[48:55], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[16:23], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[48:55], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[80:87], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[16:19], v96, s[22:23] offset:0
    global_load_b128 v[20:23], v96, s[22:23] offset:16
    global_load_b128 v[48:51], v153, s[22:23] offset:0
    global_load_b128 v[52:55], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[80:87], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[72:75], v250, s[22:23] offset:0
    global_load_b128 v[76:79], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[80:87], v[242:249]
    s_cbranch_scc1 .Ltail7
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
    global_load_b128 v[133:136], v253, s[22:23]
    s_waitcnt vmcnt(15)
    ds_store_b128 v254, v[137:140] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[24:31], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[56:63], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:2816
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[88:95], v[218:225]
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[24:31], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[56:63], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[24:31], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[56:63], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[24:31], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[56:63], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[88:95], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[24:27], v96, s[22:23] offset:0
    global_load_b128 v[28:31], v96, s[22:23] offset:16
    global_load_b128 v[56:59], v153, s[22:23] offset:0
    global_load_b128 v[60:63], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[88:95], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[80:83], v250, s[22:23] offset:0
    global_load_b128 v[84:87], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[88:95], v[242:249]
    s_cbranch_scc1 .Ltail8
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
    global_load_b128 v[137:140], v253, s[22:23]
    s_waitcnt vmcnt(15)
    ds_store_b128 v254, v[141:144] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[0:7], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[32:39], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:768
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[64:71], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[0:7], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[32:39], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[0:7], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[32:39], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[0:7], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[32:39], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[64:71], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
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
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[64:71], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[88:91], v250, s[22:23] offset:0
    global_load_b128 v[92:95], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[64:71], v[242:249]
    s_cbranch_scc1 .Ltail9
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
    global_load_b128 v[141:144], v253, s[22:23]
    s_waitcnt vmcnt(15)
    ds_store_b128 v254, v[145:148] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[8:15], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[40:47], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:2816
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[72:79], v[218:225]
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[8:15], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[40:47], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[8:15], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[40:47], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[8:15], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[40:47], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[72:79], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[8:11], v96, s[22:23] offset:0
    global_load_b128 v[12:15], v96, s[22:23] offset:16
    global_load_b128 v[40:43], v153, s[22:23] offset:0
    global_load_b128 v[44:47], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[72:79], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[64:67], v250, s[22:23] offset:0
    global_load_b128 v[68:71], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[72:79], v[242:249]
    s_cbranch_scc1 .Ltail10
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
    global_load_b128 v[145:148], v253, s[22:23]
    s_waitcnt vmcnt(15)
    ds_store_b128 v254, v[149:152] offset:2048
    ds_load_b128 v[105:108], v251 offset:256
    ds_load_b128 v[109:112], v252 offset:1280
    ds_load_b128 v[113:116], v251 offset:512
    ds_load_b128 v[117:120], v252 offset:1536
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[16:23], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[48:55], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:768
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[80:87], v[218:225]
    ds_load_b128 v[125:128], v252 offset:1792
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[16:23], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[48:55], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[16:23], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[48:55], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[16:23], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[48:55], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:2048
    ds_load_b128 v[101:104], v252 offset:3072
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[80:87], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[16:19], v96, s[22:23] offset:0
    global_load_b128 v[20:23], v96, s[22:23] offset:16
    global_load_b128 v[48:51], v153, s[22:23] offset:0
    global_load_b128 v[52:55], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[80:87], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[72:75], v250, s[22:23] offset:0
    global_load_b128 v[76:79], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_eq_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[80:87], v[242:249]
    s_cbranch_scc1 .Ltail11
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
    global_load_b128 v[149:152], v253, s[22:23]
    s_waitcnt vmcnt(15)
    ds_store_b128 v254, v[129:132] offset:0
    ds_load_b128 v[105:108], v251 offset:2304
    ds_load_b128 v[109:112], v252 offset:3328
    ds_load_b128 v[113:116], v251 offset:2560
    ds_load_b128 v[117:120], v252 offset:3584
    s_waitcnt_depctr depctr_va_vdst(1)
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[24:31], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[56:63], v[186:193]
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[121:124], v251 offset:2816
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[88:95], v[218:225]
    ds_load_b128 v[125:128], v252 offset:3840
    s_waitcnt lgkmcnt(0)
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[24:31], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[56:63], v[194:201]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[24:31], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[56:63], v[202:209]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[24:31], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[56:63], v[210:217]
    s_barrier
    s_waitcnt_depctr depctr_va_vdst(1)
    ds_load_b128 v[97:100], v251 offset:0
    ds_load_b128 v[101:104], v252 offset:1024
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[88:95], v[226:233]
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
    s_waitcnt_depctr depctr_va_vdst(1)
    global_load_b128 v[24:27], v96, s[22:23] offset:0
    global_load_b128 v[28:31], v96, s[22:23] offset:16
    global_load_b128 v[56:59], v153, s[22:23] offset:0
    global_load_b128 v[60:63], v153, s[22:23] offset:16
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[88:95], v[234:241]
    s_addc_u32 s23, s5, 0
    global_load_b128 v[80:83], v250, s[22:23] offset:0
    global_load_b128 v[84:87], v250, s[22:23] offset:16
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
    s_cmp_gt_u32 s19, 1
    s_waitcnt_depctr depctr_va_vdst(0)
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[88:95], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[0:7], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[32:39], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[64:71], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[0:7], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[32:39], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[64:71], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[0:7], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[32:39], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[64:71], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[0:7], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[32:39], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[64:71], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[8:15], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[40:47], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[72:79], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[8:15], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[40:47], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[72:79], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[8:15], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[40:47], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[72:79], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[8:15], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[40:47], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[72:79], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[16:23], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[48:55], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[80:87], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[16:23], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[48:55], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[80:87], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[16:23], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[48:55], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[80:87], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[16:23], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[48:55], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[80:87], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[24:31], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[56:63], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[88:95], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[24:31], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[56:63], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[88:95], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[24:31], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[56:63], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[88:95], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[24:31], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[56:63], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[88:95], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[0:7], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[32:39], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[64:71], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[0:7], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[32:39], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[64:71], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[0:7], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[32:39], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[64:71], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[0:7], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[32:39], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[64:71], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[8:15], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[40:47], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[72:79], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[8:15], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[40:47], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[72:79], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[8:15], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[40:47], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[72:79], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[8:15], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[40:47], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[72:79], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[16:23], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[48:55], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[80:87], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[16:23], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[48:55], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[80:87], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[16:23], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[48:55], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[80:87], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[16:23], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[48:55], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[80:87], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[24:31], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[56:63], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[88:95], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[24:31], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[56:63], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[88:95], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[24:31], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[56:63], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[88:95], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[24:31], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[56:63], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[88:95], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[0:7], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[32:39], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[64:71], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[0:7], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[32:39], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[64:71], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[0:7], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[32:39], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[64:71], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[0:7], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[32:39], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[64:71], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[8:15], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[40:47], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[72:79], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[8:15], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[40:47], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[72:79], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[8:15], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[40:47], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[72:79], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[8:15], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[40:47], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[72:79], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[16:23], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[48:55], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[80:87], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[16:23], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[48:55], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[80:87], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[16:23], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[48:55], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[80:87], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[16:23], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[48:55], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[80:87], v[242:249]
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
    v_wmma_f32_16x16x16_f16 v[154:161], v[97:104], v[24:31], v[154:161]
    v_wmma_f32_16x16x16_f16 v[186:193], v[97:104], v[56:63], v[186:193]
    v_wmma_f32_16x16x16_f16 v[218:225], v[97:104], v[88:95], v[218:225]
    v_wmma_f32_16x16x16_f16 v[162:169], v[105:112], v[24:31], v[162:169]
    v_wmma_f32_16x16x16_f16 v[194:201], v[105:112], v[56:63], v[194:201]
    v_wmma_f32_16x16x16_f16 v[226:233], v[105:112], v[88:95], v[226:233]
    v_wmma_f32_16x16x16_f16 v[170:177], v[113:120], v[24:31], v[170:177]
    v_wmma_f32_16x16x16_f16 v[202:209], v[113:120], v[56:63], v[202:209]
    v_wmma_f32_16x16x16_f16 v[234:241], v[113:120], v[88:95], v[234:241]
    v_wmma_f32_16x16x16_f16 v[178:185], v[121:128], v[24:31], v[178:185]
    v_wmma_f32_16x16x16_f16 v[210:217], v[121:128], v[56:63], v[210:217]
    v_wmma_f32_16x16x16_f16 v[242:249], v[121:128], v[88:95], v[242:249]
    s_branch .Lconsume
.Lconsume:
    s_waitcnt vmcnt(0) lgkmcnt(0)
    s_waitcnt_depctr depctr_va_vdst(0)
    s_barrier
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
    v_and_b32 v4, 31, v0
    v_lshlrev_b32 v1, 11, v1
    v_and_b32 v5, 15, v4
    v_lshl_add_u32 v5, v5, 6, v1
    v_lshrrev_b32 v7, 4, v4
    v_lshl_add_u32 v5, v7, 5, v5
    v_lshl_add_u32 v6, v4, 4, v1
    v_add_nc_u32 v2, s16, v2
    v_lshrrev_b32 v7, 2, v4
    v_add_nc_u32 v2, v7, v2
    v_mul_lo_u32 v2, s15, v2
    v_add_nc_u32 v3, s17, v3
    v_and_b32 v7, 3, v4
    v_lshl_add_u32 v3, v7, 2, v3
    v_add_nc_u32 v2, v2, v3
    v_lshlrev_b32 v2, 2, v2
    s_lshl_b32 s31, s15, 5
    s_waitcnt_depctr depctr_va_vdst(0)
    ds_store_b128 v5, v[154:157] offset:0
    ds_store_b128 v5, v[158:161] offset:16
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v5, v[162:165] offset:1024
    ds_store_b128 v5, v[166:169] offset:1040
    ds_load_b128 v[154:157], v6 offset:0
    ds_load_b128 v[158:161], v6 offset:512
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v5, v[170:173] offset:0
    ds_store_b128 v5, v[174:177] offset:16
    ds_load_b128 v[162:165], v6 offset:1024
    ds_load_b128 v[166:169], v6 offset:1536
    s_mov_b32 s32, 0
    s_mov_b32 s33, 0
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[154:157], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[158:161], s[8:9]
    s_waitcnt_vscnt null, 0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v5, v[178:181] offset:1024
    ds_store_b128 v5, v[182:185] offset:1040
    ds_load_b128 v[170:173], v6 offset:0
    ds_load_b128 v[174:177], v6 offset:512
    s_mov_b32 s32, 0
    s_mov_b32 s33, 1
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[162:165], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[166:169], s[8:9]
    s_waitcnt_vscnt null, 0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v5, v[186:189] offset:0
    ds_store_b128 v5, v[190:193] offset:16
    ds_load_b128 v[178:181], v6 offset:1024
    ds_load_b128 v[182:185], v6 offset:1536
    s_mov_b32 s32, 0
    s_mov_b32 s33, 2
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[170:173], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[174:177], s[8:9]
    s_waitcnt_vscnt null, 0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v5, v[194:197] offset:1024
    ds_store_b128 v5, v[198:201] offset:1040
    ds_load_b128 v[186:189], v6 offset:0
    ds_load_b128 v[190:193], v6 offset:512
    s_mov_b32 s32, 0
    s_mov_b32 s33, 3
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[178:181], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[182:185], s[8:9]
    s_waitcnt_vscnt null, 0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v5, v[202:205] offset:0
    ds_store_b128 v5, v[206:209] offset:16
    ds_load_b128 v[194:197], v6 offset:1024
    ds_load_b128 v[198:201], v6 offset:1536
    s_mov_b32 s32, 1
    s_mov_b32 s33, 0
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[186:189], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[190:193], s[8:9]
    s_waitcnt_vscnt null, 0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v5, v[210:213] offset:1024
    ds_store_b128 v5, v[214:217] offset:1040
    ds_load_b128 v[202:205], v6 offset:0
    ds_load_b128 v[206:209], v6 offset:512
    s_mov_b32 s32, 1
    s_mov_b32 s33, 1
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[194:197], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[198:201], s[8:9]
    s_waitcnt_vscnt null, 0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v5, v[218:221] offset:0
    ds_store_b128 v5, v[222:225] offset:16
    ds_load_b128 v[210:213], v6 offset:1024
    ds_load_b128 v[214:217], v6 offset:1536
    s_mov_b32 s32, 1
    s_mov_b32 s33, 2
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[202:205], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[206:209], s[8:9]
    s_waitcnt_vscnt null, 0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v5, v[226:229] offset:1024
    ds_store_b128 v5, v[230:233] offset:1040
    ds_load_b128 v[218:221], v6 offset:0
    ds_load_b128 v[222:225], v6 offset:512
    s_mov_b32 s32, 1
    s_mov_b32 s33, 3
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[210:213], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[214:217], s[8:9]
    s_waitcnt_vscnt null, 0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v5, v[234:237] offset:0
    ds_store_b128 v5, v[238:241] offset:16
    ds_load_b128 v[226:229], v6 offset:1024
    ds_load_b128 v[230:233], v6 offset:1536
    s_mov_b32 s32, 2
    s_mov_b32 s33, 0
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[218:221], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[222:225], s[8:9]
    s_waitcnt_vscnt null, 0
    s_waitcnt lgkmcnt(0)
    ds_store_b128 v5, v[242:245] offset:1024
    ds_store_b128 v5, v[246:249] offset:1040
    ds_load_b128 v[234:237], v6 offset:0
    ds_load_b128 v[238:241], v6 offset:512
    s_mov_b32 s32, 2
    s_mov_b32 s33, 1
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[226:229], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[230:233], s[8:9]
    s_waitcnt_vscnt null, 0
    s_waitcnt lgkmcnt(0)
    ds_load_b128 v[242:245], v6 offset:1024
    ds_load_b128 v[246:249], v6 offset:1536
    s_mov_b32 s32, 2
    s_mov_b32 s33, 2
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[234:237], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[238:241], s[8:9]
    s_waitcnt_vscnt null, 0
    s_waitcnt lgkmcnt(0)
    s_mov_b32 s32, 2
    s_mov_b32 s33, 3
    s_mul_i32 s32, s32, s15
    s_add_u32 s32, s32, s33
    s_lshl_b32 s32, s32, 6
    v_add_nc_u32 v7, s32, v2
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[242:245], s[8:9]
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v7, s31, v7
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b128 v7, v[246:249], s[8:9]
    s_waitcnt_vscnt null, 0
    s_endpgm
.Lend:
.size gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c, .Lend-gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c
.amdhsa_group_segment_fixed_size 8192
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
    .name: gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c
    .symbol: gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 48
    .group_segment_fixed_size: 8192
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
