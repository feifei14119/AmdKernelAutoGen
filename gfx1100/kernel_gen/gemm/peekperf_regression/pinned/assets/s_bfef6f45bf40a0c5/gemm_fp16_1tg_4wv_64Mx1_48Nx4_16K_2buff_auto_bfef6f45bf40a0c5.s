// Frozen Design s_bfef6f45bf40a0c5, physical period 4 TileK
.amdhsa_code_object_version 6

.set s_karg,       0
.set s_tg,         2
.set s_a,          4
.set s_b,          6
.set s_c,          8
.set s_n,         10
.set s_k,         12
.set s_lda,       13
.set s_ldb,       14
.set s_ldc,       15
.set s_block_row, 16
.set s_block_col, 17
.set s_tiles,     18
.set s_left,      19
.set s_pos,       20
.set s_byte_k,    21
.set s_tile_a,    22
.set s_tile_b,    24
.set s_cols,      26
.set s_divisor,   27
.set s_bit,       28
.set s_half,      29
.set s_unused_q,  30
.set s_c_step,    31

.set SGPR_COUNT, 48
.set VGPR_COUNT, 247
.set LDS_BYTES, 4096
.set ARG_A, 0
.set ARG_C, 16
.set ARG_N, 28
.set ARG_K, 32
// ======================================================================
// 辅助函数
// ======================================================================

.macro load_kernargs
    s_load_b128 s[s_a:s_b+1], s[s_karg:s_karg+1], ARG_A
    s_load_b64  s[s_c:s_c+1], s[s_karg:s_karg+1], ARG_C
    s_load_b32  s[s_n], s[s_karg:s_karg+1], ARG_N
    s_load_b128 s[s_k:s_ldc], s[s_karg:s_karg+1], ARG_K
.endm

.macro divmod_u32 q, rem, num, denom
    s_mov_b32 s[\q], 0
    s_mov_b32 s[\rem], s[\num]
    s_cmp_lt_u32 s[\rem], s[\denom]
    s_cbranch_scc1 .Ldiv_done\@
    s_mov_b32 s[s_divisor], s[\denom]
    s_mov_b32 s[s_bit], 1
    s_lshr_b32 s[s_half], s[\rem], 1
.Ldiv_align\@:
    s_cmp_gt_u32 s[s_divisor], s[s_half]
    s_cbranch_scc1 .Ldiv_scan\@
    s_lshl_b32 s[s_divisor], s[s_divisor], 1
    s_lshl_b32 s[s_bit], s[s_bit], 1
    s_branch .Ldiv_align\@
.Ldiv_scan\@:
    s_cmp_lt_u32 s[\rem], s[s_divisor]
    s_cbranch_scc1 .Ldiv_shift\@
    s_sub_u32 s[\rem], s[\rem], s[s_divisor]
    s_or_b32 s[\q], s[\q], s[s_bit]
.Ldiv_shift\@:
    s_lshr_b32 s[s_divisor], s[s_divisor], 1
    s_lshr_b32 s[s_bit], s[s_bit], 1
    s_cbranch_scc1 .Ldiv_scan\@
.Ldiv_done\@:
.endm


.macro get_indices
    s_load_b32 s11, s[0:1], 24
    load_kernargs
    s_waitcnt lgkmcnt(0)
    s_lshr_b32 s26, s11, 6
    s_mul_i32 s26, s26, 0x1
    divmod_u32 17, 16, 2, 26
    s_mul_i32 s16, s16, 64
    s_mul_i32 s17, s17, 192
    s_lshr_b32 s18, s12, 4
    s_mul_i32 s18, s18, 0x1
    s_mov_b32 s19, s18
    s_mov_b32 s20, 0
.endm
.macro product_addresses
    v_readfirstlane_b32 s3, v0
    v_lshrrev_b32 v1, 5, v0
    v_mul_lo_u32 v2, 8, v1
    v_lshrrev_b32 v2, 5, v2
    v_mul_lo_u32 v3, 4, v2
    v_sub_nc_u32 v3, v1, v3
    v_mul_lo_u32 v2, 64, v2
    v_mul_lo_u32 v3, 48, v3
    v_and_b32 v4, 15, v0
    v_add_nc_u32 v2, v2, v4
    v_add_nc_u32 v3, v3, v4
    v_xor_b32 v48, 0, v2
    v_lshlrev_b32 v48, 4, v48
    v_xor_b32 v145, 4, v2
    v_lshlrev_b32 v145, 4, v145
    v_add_nc_u32 v4, 0, v0
    v_mul_lo_u32 v5, 128, v4
    v_lshrrev_b32 v5, 8, v5
    v_mul_lo_u32 v6, 2, v5
    v_sub_nc_u32 v6, v4, v6
    v_add_nc_u32 v242, s16, v5
    v_mul_lo_u32 v242, s13, v242
    v_lshlrev_b32 v7, 4, v6
    v_lshl_add_u32 v242, v242, 1, v7
    v_mul_lo_u32 v7, 4, v6
    v_and_b32 v7, 7, v7
    v_xor_b32 v5, v5, v7
    v_mul_lo_u32 v6, 64, v6
    v_add_nc_u32 v243, v5, v6
    v_lshlrev_b32 v243, 4, v243
    v_add_nc_u32 v244, s17, v3
    v_add_nc_u32 v244, 0, v244
    v_mul_lo_u32 v244, s14, v244
    v_lshlrev_b32 v244, 1, v244
    v_add_nc_u32 v245, s17, v3
    v_add_nc_u32 v245, 16, v245
    v_mul_lo_u32 v245, s14, v245
    v_lshlrev_b32 v245, 1, v245
    v_add_nc_u32 v246, s17, v3
    v_add_nc_u32 v246, 32, v246
    v_mul_lo_u32 v246, s14, v246
    v_lshlrev_b32 v246, 1, v246
.endm
.macro fill_zero_0_0
    v_mov_b32 v146, 0
    v_mov_b32 v147, 0
    v_mov_b32 v148, 0
    v_mov_b32 v149, 0
    v_mov_b32 v150, 0
    v_mov_b32 v151, 0
    v_mov_b32 v152, 0
    v_mov_b32 v153, 0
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
.endm
.macro address_fill_load_A_0_0
    s_cmp_gt_u32 s19, 0
    s_cselect_b32 s21, 0, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
.endm
.macro fill_load_A_0_0
    global_load_b128 v[32:35], v242, s[22:23]
.endm
.macro address_fill_load_A_1_0
    s_cmp_gt_u32 s19, 1
    s_cselect_b32 s21, 1, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
.endm
.macro fill_load_A_1_0
    global_load_b128 v[36:39], v242, s[22:23]
.endm
.macro address_fill_read_B0_0_0
    s_cmp_gt_u32 s19, 0
    s_cselect_b32 s21, 0, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro fill_read_B0_0_0
    global_load_b128 v[49:52], v244, s[22:23] offset:0
    global_load_b128 v[53:56], v244, s[22:23] offset:16
.endm
.macro fill_read_B1_0_0
    global_load_b128 v[81:84], v245, s[22:23] offset:0
    global_load_b128 v[85:88], v245, s[22:23] offset:16
.endm
.macro address_fill_load_A_2_0
    s_cmp_gt_u32 s19, 2
    s_cselect_b32 s21, 2, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
.endm
.macro fill_load_A_2_0
    global_load_b128 v[40:43], v242, s[22:23]
.endm
.macro address_fill_read_B0_1_0
    s_cmp_gt_u32 s19, 1
    s_cselect_b32 s21, 1, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro fill_read_B0_1_0
    global_load_b128 v[57:60], v244, s[22:23] offset:0
    global_load_b128 v[61:64], v244, s[22:23] offset:16
.endm
.macro fill_read_B1_1_0
    global_load_b128 v[89:92], v245, s[22:23] offset:0
    global_load_b128 v[93:96], v245, s[22:23] offset:16
.endm
.macro address_fill_read_B2_0_0
    s_cmp_gt_u32 s19, 0
    s_cselect_b32 s21, 0, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro fill_read_B2_0_0
    global_load_b128 v[113:116], v246, s[22:23] offset:0
    global_load_b128 v[117:120], v246, s[22:23] offset:16
.endm
.macro address_fill_load_A_3_0
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
.endm
.macro fill_load_A_3_0
    global_load_b128 v[44:47], v242, s[22:23]
.endm
.macro address_fill_read_B0_2_0
    s_cmp_gt_u32 s19, 2
    s_cselect_b32 s21, 2, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro fill_read_B0_2_0
    global_load_b128 v[65:68], v244, s[22:23] offset:0
    global_load_b128 v[69:72], v244, s[22:23] offset:16
.endm
.macro fill_read_B1_2_0
    global_load_b128 v[97:100], v245, s[22:23] offset:0
    global_load_b128 v[101:104], v245, s[22:23] offset:16
.endm
.macro address_fill_read_B2_1_0
    s_cmp_gt_u32 s19, 1
    s_cselect_b32 s21, 1, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro fill_read_B2_1_0
    global_load_b128 v[121:124], v246, s[22:23] offset:0
    global_load_b128 v[125:128], v246, s[22:23] offset:16
.endm
.macro fill_write_A_0_0
    ds_store_b128 v243, v[32:35] offset:0
.endm
.macro address_fill_load_A_4_0
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
.endm
.macro fill_load_A_4_0
    global_load_b128 v[32:35], v242, s[22:23]
.endm
.macro fill_pub1_0_0
    s_barrier
.endm
.macro fill_read_A0_0_0
    ds_load_b128 v[0:3], v48 offset:0
    ds_load_b128 v[4:7], v145 offset:1024
.endm
.macro address_fill_read_B0_3_0
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro fill_read_B0_3_0
    global_load_b128 v[73:76], v244, s[22:23] offset:0
    global_load_b128 v[77:80], v244, s[22:23] offset:16
.endm
.macro fill_read_B1_3_0
    global_load_b128 v[105:108], v245, s[22:23] offset:0
    global_load_b128 v[109:112], v245, s[22:23] offset:16
.endm
.macro address_fill_read_B2_2_0
    s_cmp_gt_u32 s19, 2
    s_cselect_b32 s21, 2, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro fill_read_B2_2_0
    global_load_b128 v[129:132], v246, s[22:23] offset:0
    global_load_b128 v[133:136], v246, s[22:23] offset:16
.endm
.macro prologue
    product_addresses
    fill_zero_0_0
    address_fill_load_A_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    fill_load_A_0_0
    address_fill_load_A_1_0
    fill_load_A_1_0
    address_fill_read_B0_0_0
    fill_read_B0_0_0
    fill_read_B1_0_0
    address_fill_load_A_2_0
    fill_load_A_2_0
    address_fill_read_B0_1_0
    fill_read_B0_1_0
    fill_read_B1_1_0
    address_fill_read_B2_0_0
    fill_read_B2_0_0
    address_fill_load_A_3_0
    fill_load_A_3_0
    address_fill_read_B0_2_0
    fill_read_B0_2_0
    fill_read_B1_2_0
    address_fill_read_B2_1_0
    fill_read_B2_1_0
    s_waitcnt vmcnt(19)
    fill_write_A_0_0
    s_waitcnt lgkmcnt(0)
    address_fill_load_A_4_0
    fill_load_A_4_0
    fill_pub1_0_0
    fill_read_A0_0_0
    address_fill_read_B0_3_0
    fill_read_B0_3_0
    fill_read_B1_3_0
    address_fill_read_B2_2_0
    fill_read_B2_2_0
.endm
.macro tile0_write_A_1_0
    ds_store_b128 v243, v[36:39] offset:2048
.endm
.macro address_tile0_load_A_5_0
    s_cmp_gt_u32 s19, 5
    s_cselect_b32 s21, 5, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
.endm
.macro tile0_load_A_5_0
    global_load_b128 v[36:39], v242, s[22:23]
.endm
.macro tile0_read_A1_0_0
    ds_load_b128 v[8:11], v48 offset:256
    ds_load_b128 v[12:15], v145 offset:1280
.endm
.macro tile0_read_A2_0_0
    ds_load_b128 v[16:19], v48 offset:512
    ds_load_b128 v[20:23], v145 offset:1536
.endm
.macro tile0_read_A3_0_0
    ds_load_b128 v[24:27], v48 offset:768
    ds_load_b128 v[28:31], v145 offset:1792
.endm
.macro tile0_pub1_1_0
    s_barrier
.endm
.macro tile0_accG0_0_0
    v_wmma_f32_16x16x16_f16 v[146:153], v[0:7], v[49:56], v[146:153]
.endm
.macro tile0_accG1_0_0
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[81:88], v[154:161]
.endm
.macro tile0_accG2_0_0
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[113:120], v[162:169]
.endm
.macro tile0_read_A0_1_0
    ds_load_b128 v[0:3], v48 offset:2048
    ds_load_b128 v[4:7], v145 offset:3072
.endm
.macro tile0_accG3_0_0
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[49:56], v[170:177]
.endm
.macro tile0_accG4_0_0
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[81:88], v[178:185]
.endm
.macro tile0_accG5_0_0
    v_wmma_f32_16x16x16_f16 v[186:193], v[8:15], v[113:120], v[186:193]
.endm
.macro tile0_accG6_0_0
    v_wmma_f32_16x16x16_f16 v[194:201], v[16:23], v[49:56], v[194:201]
.endm
.macro tile0_accG7_0_0
    v_wmma_f32_16x16x16_f16 v[202:209], v[16:23], v[81:88], v[202:209]
.endm
.macro tile0_accG8_0_0
    v_wmma_f32_16x16x16_f16 v[210:217], v[16:23], v[113:120], v[210:217]
.endm
.macro tile0_accG9_0_0
    v_wmma_f32_16x16x16_f16 v[218:225], v[24:31], v[49:56], v[218:225]
.endm
.macro address_tile0_read_B0_4_0
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro tile0_read_B0_4_0
    global_load_b128 v[49:52], v244, s[22:23] offset:0
    global_load_b128 v[53:56], v244, s[22:23] offset:16
.endm
.macro tile0_accG10_0_0
    v_wmma_f32_16x16x16_f16 v[226:233], v[24:31], v[81:88], v[226:233]
.endm
.macro tile0_read_B1_4_0
    global_load_b128 v[81:84], v245, s[22:23] offset:0
    global_load_b128 v[85:88], v245, s[22:23] offset:16
.endm
.macro tile0_accG11_0_0
    v_wmma_f32_16x16x16_f16 v[234:241], v[24:31], v[113:120], v[234:241]
.endm
.macro address_tile0_read_B2_3_0
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro tile0_read_B2_3_0
    global_load_b128 v[137:140], v246, s[22:23] offset:0
    global_load_b128 v[141:144], v246, s[22:23] offset:16
.endm
.macro step_0
    s_waitcnt vmcnt(14)
    tile0_write_A_1_0
    s_waitcnt lgkmcnt(0)
    address_tile0_load_A_5_0
    tile0_load_A_5_0
    tile0_read_A1_0_0
    tile0_read_A2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile0_read_A3_0_0
    s_waitcnt lgkmcnt(0)
    tile0_pub1_1_0
    tile0_accG0_0_0
    tile0_accG1_0_0
    tile0_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile0_read_A0_1_0
    tile0_accG3_0_0
    tile0_accG4_0_0
    tile0_accG5_0_0
    tile0_accG6_0_0
    tile0_accG7_0_0
    tile0_accG8_0_0
    tile0_accG9_0_0
    address_tile0_read_B0_4_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile0_read_B0_4_0
    tile0_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile0_read_B1_4_0
    tile0_accG11_0_0
    address_tile0_read_B2_3_0
    tile0_read_B2_3_0
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
.endm
.macro end0_read_A1_0_0
    ds_load_b128 v[8:11], v48 offset:256
    ds_load_b128 v[12:15], v145 offset:1280
.endm
.macro end0_read_A2_0_0
    ds_load_b128 v[16:19], v48 offset:512
    ds_load_b128 v[20:23], v145 offset:1536
.endm
.macro end0_read_A3_0_0
    ds_load_b128 v[24:27], v48 offset:768
    ds_load_b128 v[28:31], v145 offset:1792
.endm
.macro end0_accG0_0_0
    v_wmma_f32_16x16x16_f16 v[146:153], v[0:7], v[49:56], v[146:153]
.endm
.macro end0_accG1_0_0
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[81:88], v[154:161]
.endm
.macro end0_accG2_0_0
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[113:120], v[162:169]
.endm
.macro end0_accG3_0_0
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[49:56], v[170:177]
.endm
.macro end0_accG4_0_0
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[81:88], v[178:185]
.endm
.macro end0_accG5_0_0
    v_wmma_f32_16x16x16_f16 v[186:193], v[8:15], v[113:120], v[186:193]
.endm
.macro end0_accG6_0_0
    v_wmma_f32_16x16x16_f16 v[194:201], v[16:23], v[49:56], v[194:201]
.endm
.macro end0_accG7_0_0
    v_wmma_f32_16x16x16_f16 v[202:209], v[16:23], v[81:88], v[202:209]
.endm
.macro end0_accG8_0_0
    v_wmma_f32_16x16x16_f16 v[210:217], v[16:23], v[113:120], v[210:217]
.endm
.macro end0_accG9_0_0
    v_wmma_f32_16x16x16_f16 v[218:225], v[24:31], v[49:56], v[218:225]
.endm
.macro end0_accG10_0_0
    v_wmma_f32_16x16x16_f16 v[226:233], v[24:31], v[81:88], v[226:233]
.endm
.macro end0_accG11_0_0
    v_wmma_f32_16x16x16_f16 v[234:241], v[24:31], v[113:120], v[234:241]
.endm
.macro tile1_write_A_1_0
    ds_store_b128 v243, v[40:43] offset:0
.endm
.macro address_tile1_load_A_5_0
    s_cmp_gt_u32 s19, 5
    s_cselect_b32 s21, 5, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
.endm
.macro tile1_load_A_5_0
    global_load_b128 v[40:43], v242, s[22:23]
.endm
.macro tile1_read_A1_0_0
    ds_load_b128 v[8:11], v48 offset:2304
    ds_load_b128 v[12:15], v145 offset:3328
.endm
.macro tile1_read_A2_0_0
    ds_load_b128 v[16:19], v48 offset:2560
    ds_load_b128 v[20:23], v145 offset:3584
.endm
.macro tile1_read_A3_0_0
    ds_load_b128 v[24:27], v48 offset:2816
    ds_load_b128 v[28:31], v145 offset:3840
.endm
.macro tile1_pub1_1_0
    s_barrier
.endm
.macro tile1_accG0_0_0
    v_wmma_f32_16x16x16_f16 v[146:153], v[0:7], v[57:64], v[146:153]
.endm
.macro tile1_accG1_0_0
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[89:96], v[154:161]
.endm
.macro tile1_accG2_0_0
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[121:128], v[162:169]
.endm
.macro tile1_read_A0_1_0
    ds_load_b128 v[0:3], v48 offset:0
    ds_load_b128 v[4:7], v145 offset:1024
.endm
.macro tile1_accG3_0_0
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[57:64], v[170:177]
.endm
.macro tile1_accG4_0_0
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[89:96], v[178:185]
.endm
.macro tile1_accG5_0_0
    v_wmma_f32_16x16x16_f16 v[186:193], v[8:15], v[121:128], v[186:193]
.endm
.macro tile1_accG6_0_0
    v_wmma_f32_16x16x16_f16 v[194:201], v[16:23], v[57:64], v[194:201]
.endm
.macro tile1_accG7_0_0
    v_wmma_f32_16x16x16_f16 v[202:209], v[16:23], v[89:96], v[202:209]
.endm
.macro tile1_accG8_0_0
    v_wmma_f32_16x16x16_f16 v[210:217], v[16:23], v[121:128], v[210:217]
.endm
.macro tile1_accG9_0_0
    v_wmma_f32_16x16x16_f16 v[218:225], v[24:31], v[57:64], v[218:225]
.endm
.macro address_tile1_read_B0_4_0
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro tile1_read_B0_4_0
    global_load_b128 v[57:60], v244, s[22:23] offset:0
    global_load_b128 v[61:64], v244, s[22:23] offset:16
.endm
.macro tile1_accG10_0_0
    v_wmma_f32_16x16x16_f16 v[226:233], v[24:31], v[89:96], v[226:233]
.endm
.macro tile1_read_B1_4_0
    global_load_b128 v[89:92], v245, s[22:23] offset:0
    global_load_b128 v[93:96], v245, s[22:23] offset:16
.endm
.macro tile1_accG11_0_0
    v_wmma_f32_16x16x16_f16 v[234:241], v[24:31], v[121:128], v[234:241]
.endm
.macro address_tile1_read_B2_3_0
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro tile1_read_B2_3_0
    global_load_b128 v[113:116], v246, s[22:23] offset:0
    global_load_b128 v[117:120], v246, s[22:23] offset:16
.endm
.macro step_1
    s_waitcnt vmcnt(14)
    tile1_write_A_1_0
    s_waitcnt lgkmcnt(0)
    address_tile1_load_A_5_0
    tile1_load_A_5_0
    tile1_read_A1_0_0
    tile1_read_A2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile1_read_A3_0_0
    s_waitcnt lgkmcnt(0)
    tile1_pub1_1_0
    tile1_accG0_0_0
    tile1_accG1_0_0
    tile1_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile1_read_A0_1_0
    tile1_accG3_0_0
    tile1_accG4_0_0
    tile1_accG5_0_0
    tile1_accG6_0_0
    tile1_accG7_0_0
    tile1_accG8_0_0
    tile1_accG9_0_0
    address_tile1_read_B0_4_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile1_read_B0_4_0
    tile1_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile1_read_B1_4_0
    tile1_accG11_0_0
    address_tile1_read_B2_3_0
    tile1_read_B2_3_0
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
.endm
.macro end1_read_A1_0_0
    ds_load_b128 v[8:11], v48 offset:2304
    ds_load_b128 v[12:15], v145 offset:3328
.endm
.macro end1_read_A2_0_0
    ds_load_b128 v[16:19], v48 offset:2560
    ds_load_b128 v[20:23], v145 offset:3584
.endm
.macro end1_read_A3_0_0
    ds_load_b128 v[24:27], v48 offset:2816
    ds_load_b128 v[28:31], v145 offset:3840
.endm
.macro end1_accG0_0_0
    v_wmma_f32_16x16x16_f16 v[146:153], v[0:7], v[57:64], v[146:153]
.endm
.macro end1_accG1_0_0
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[89:96], v[154:161]
.endm
.macro end1_accG2_0_0
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[121:128], v[162:169]
.endm
.macro end1_accG3_0_0
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[57:64], v[170:177]
.endm
.macro end1_accG4_0_0
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[89:96], v[178:185]
.endm
.macro end1_accG5_0_0
    v_wmma_f32_16x16x16_f16 v[186:193], v[8:15], v[121:128], v[186:193]
.endm
.macro end1_accG6_0_0
    v_wmma_f32_16x16x16_f16 v[194:201], v[16:23], v[57:64], v[194:201]
.endm
.macro end1_accG7_0_0
    v_wmma_f32_16x16x16_f16 v[202:209], v[16:23], v[89:96], v[202:209]
.endm
.macro end1_accG8_0_0
    v_wmma_f32_16x16x16_f16 v[210:217], v[16:23], v[121:128], v[210:217]
.endm
.macro end1_accG9_0_0
    v_wmma_f32_16x16x16_f16 v[218:225], v[24:31], v[57:64], v[218:225]
.endm
.macro end1_accG10_0_0
    v_wmma_f32_16x16x16_f16 v[226:233], v[24:31], v[89:96], v[226:233]
.endm
.macro end1_accG11_0_0
    v_wmma_f32_16x16x16_f16 v[234:241], v[24:31], v[121:128], v[234:241]
.endm
.macro tile2_write_A_1_0
    ds_store_b128 v243, v[44:47] offset:2048
.endm
.macro address_tile2_load_A_5_0
    s_cmp_gt_u32 s19, 5
    s_cselect_b32 s21, 5, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
.endm
.macro tile2_load_A_5_0
    global_load_b128 v[44:47], v242, s[22:23]
.endm
.macro tile2_read_A1_0_0
    ds_load_b128 v[8:11], v48 offset:256
    ds_load_b128 v[12:15], v145 offset:1280
.endm
.macro tile2_read_A2_0_0
    ds_load_b128 v[16:19], v48 offset:512
    ds_load_b128 v[20:23], v145 offset:1536
.endm
.macro tile2_read_A3_0_0
    ds_load_b128 v[24:27], v48 offset:768
    ds_load_b128 v[28:31], v145 offset:1792
.endm
.macro tile2_pub1_1_0
    s_barrier
.endm
.macro tile2_accG0_0_0
    v_wmma_f32_16x16x16_f16 v[146:153], v[0:7], v[65:72], v[146:153]
.endm
.macro tile2_accG1_0_0
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[97:104], v[154:161]
.endm
.macro tile2_accG2_0_0
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[129:136], v[162:169]
.endm
.macro tile2_read_A0_1_0
    ds_load_b128 v[0:3], v48 offset:2048
    ds_load_b128 v[4:7], v145 offset:3072
.endm
.macro tile2_accG3_0_0
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[65:72], v[170:177]
.endm
.macro tile2_accG4_0_0
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[97:104], v[178:185]
.endm
.macro tile2_accG5_0_0
    v_wmma_f32_16x16x16_f16 v[186:193], v[8:15], v[129:136], v[186:193]
.endm
.macro tile2_accG6_0_0
    v_wmma_f32_16x16x16_f16 v[194:201], v[16:23], v[65:72], v[194:201]
.endm
.macro tile2_accG7_0_0
    v_wmma_f32_16x16x16_f16 v[202:209], v[16:23], v[97:104], v[202:209]
.endm
.macro tile2_accG8_0_0
    v_wmma_f32_16x16x16_f16 v[210:217], v[16:23], v[129:136], v[210:217]
.endm
.macro tile2_accG9_0_0
    v_wmma_f32_16x16x16_f16 v[218:225], v[24:31], v[65:72], v[218:225]
.endm
.macro address_tile2_read_B0_4_0
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro tile2_read_B0_4_0
    global_load_b128 v[65:68], v244, s[22:23] offset:0
    global_load_b128 v[69:72], v244, s[22:23] offset:16
.endm
.macro tile2_accG10_0_0
    v_wmma_f32_16x16x16_f16 v[226:233], v[24:31], v[97:104], v[226:233]
.endm
.macro tile2_read_B1_4_0
    global_load_b128 v[97:100], v245, s[22:23] offset:0
    global_load_b128 v[101:104], v245, s[22:23] offset:16
.endm
.macro tile2_accG11_0_0
    v_wmma_f32_16x16x16_f16 v[234:241], v[24:31], v[129:136], v[234:241]
.endm
.macro address_tile2_read_B2_3_0
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro tile2_read_B2_3_0
    global_load_b128 v[121:124], v246, s[22:23] offset:0
    global_load_b128 v[125:128], v246, s[22:23] offset:16
.endm
.macro step_2
    s_waitcnt vmcnt(14)
    tile2_write_A_1_0
    s_waitcnt lgkmcnt(0)
    address_tile2_load_A_5_0
    tile2_load_A_5_0
    tile2_read_A1_0_0
    tile2_read_A2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile2_read_A3_0_0
    s_waitcnt lgkmcnt(0)
    tile2_pub1_1_0
    tile2_accG0_0_0
    tile2_accG1_0_0
    tile2_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile2_read_A0_1_0
    tile2_accG3_0_0
    tile2_accG4_0_0
    tile2_accG5_0_0
    tile2_accG6_0_0
    tile2_accG7_0_0
    tile2_accG8_0_0
    tile2_accG9_0_0
    address_tile2_read_B0_4_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile2_read_B0_4_0
    tile2_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile2_read_B1_4_0
    tile2_accG11_0_0
    address_tile2_read_B2_3_0
    tile2_read_B2_3_0
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
.endm
.macro end2_read_A1_0_0
    ds_load_b128 v[8:11], v48 offset:256
    ds_load_b128 v[12:15], v145 offset:1280
.endm
.macro end2_read_A2_0_0
    ds_load_b128 v[16:19], v48 offset:512
    ds_load_b128 v[20:23], v145 offset:1536
.endm
.macro end2_read_A3_0_0
    ds_load_b128 v[24:27], v48 offset:768
    ds_load_b128 v[28:31], v145 offset:1792
.endm
.macro end2_accG0_0_0
    v_wmma_f32_16x16x16_f16 v[146:153], v[0:7], v[65:72], v[146:153]
.endm
.macro end2_accG1_0_0
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[97:104], v[154:161]
.endm
.macro end2_accG2_0_0
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[129:136], v[162:169]
.endm
.macro end2_accG3_0_0
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[65:72], v[170:177]
.endm
.macro end2_accG4_0_0
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[97:104], v[178:185]
.endm
.macro end2_accG5_0_0
    v_wmma_f32_16x16x16_f16 v[186:193], v[8:15], v[129:136], v[186:193]
.endm
.macro end2_accG6_0_0
    v_wmma_f32_16x16x16_f16 v[194:201], v[16:23], v[65:72], v[194:201]
.endm
.macro end2_accG7_0_0
    v_wmma_f32_16x16x16_f16 v[202:209], v[16:23], v[97:104], v[202:209]
.endm
.macro end2_accG8_0_0
    v_wmma_f32_16x16x16_f16 v[210:217], v[16:23], v[129:136], v[210:217]
.endm
.macro end2_accG9_0_0
    v_wmma_f32_16x16x16_f16 v[218:225], v[24:31], v[65:72], v[218:225]
.endm
.macro end2_accG10_0_0
    v_wmma_f32_16x16x16_f16 v[226:233], v[24:31], v[97:104], v[226:233]
.endm
.macro end2_accG11_0_0
    v_wmma_f32_16x16x16_f16 v[234:241], v[24:31], v[129:136], v[234:241]
.endm
.macro tile3_write_A_1_0
    ds_store_b128 v243, v[32:35] offset:0
.endm
.macro address_tile3_load_A_5_0
    s_cmp_gt_u32 s19, 5
    s_cselect_b32 s21, 5, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s4, s21
    s_addc_u32 s23, s5, 0
.endm
.macro tile3_load_A_5_0
    global_load_b128 v[32:35], v242, s[22:23]
.endm
.macro tile3_read_A1_0_0
    ds_load_b128 v[8:11], v48 offset:2304
    ds_load_b128 v[12:15], v145 offset:3328
.endm
.macro tile3_read_A2_0_0
    ds_load_b128 v[16:19], v48 offset:2560
    ds_load_b128 v[20:23], v145 offset:3584
.endm
.macro tile3_read_A3_0_0
    ds_load_b128 v[24:27], v48 offset:2816
    ds_load_b128 v[28:31], v145 offset:3840
.endm
.macro tile3_pub1_1_0
    s_barrier
.endm
.macro tile3_accG0_0_0
    v_wmma_f32_16x16x16_f16 v[146:153], v[0:7], v[73:80], v[146:153]
.endm
.macro tile3_accG1_0_0
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[105:112], v[154:161]
.endm
.macro tile3_accG2_0_0
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[137:144], v[162:169]
.endm
.macro tile3_read_A0_1_0
    ds_load_b128 v[0:3], v48 offset:0
    ds_load_b128 v[4:7], v145 offset:1024
.endm
.macro tile3_accG3_0_0
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[73:80], v[170:177]
.endm
.macro tile3_accG4_0_0
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[105:112], v[178:185]
.endm
.macro tile3_accG5_0_0
    v_wmma_f32_16x16x16_f16 v[186:193], v[8:15], v[137:144], v[186:193]
.endm
.macro tile3_accG6_0_0
    v_wmma_f32_16x16x16_f16 v[194:201], v[16:23], v[73:80], v[194:201]
.endm
.macro tile3_accG7_0_0
    v_wmma_f32_16x16x16_f16 v[202:209], v[16:23], v[105:112], v[202:209]
.endm
.macro tile3_accG8_0_0
    v_wmma_f32_16x16x16_f16 v[210:217], v[16:23], v[137:144], v[210:217]
.endm
.macro tile3_accG9_0_0
    v_wmma_f32_16x16x16_f16 v[218:225], v[24:31], v[73:80], v[218:225]
.endm
.macro address_tile3_read_B0_4_0
    s_cmp_gt_u32 s19, 4
    s_cselect_b32 s21, 4, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro tile3_read_B0_4_0
    global_load_b128 v[73:76], v244, s[22:23] offset:0
    global_load_b128 v[77:80], v244, s[22:23] offset:16
.endm
.macro tile3_accG10_0_0
    v_wmma_f32_16x16x16_f16 v[226:233], v[24:31], v[105:112], v[226:233]
.endm
.macro tile3_read_B1_4_0
    global_load_b128 v[105:108], v245, s[22:23] offset:0
    global_load_b128 v[109:112], v245, s[22:23] offset:16
.endm
.macro tile3_accG11_0_0
    v_wmma_f32_16x16x16_f16 v[234:241], v[24:31], v[137:144], v[234:241]
.endm
.macro address_tile3_read_B2_3_0
    s_cmp_gt_u32 s19, 3
    s_cselect_b32 s21, 3, 0
    s_add_u32 s21, s21, s20
    s_cmp_ge_u32 s21, s18
    s_cselect_b32 s32, s18, 0
    s_sub_u32 s21, s21, s32
    s_mul_i32 s21, s21, 32
    s_add_u32 s22, s6, s21
    s_addc_u32 s23, s7, 0
.endm
.macro tile3_read_B2_3_0
    global_load_b128 v[129:132], v246, s[22:23] offset:0
    global_load_b128 v[133:136], v246, s[22:23] offset:16
.endm
.macro step_3
    s_waitcnt vmcnt(14)
    tile3_write_A_1_0
    s_waitcnt lgkmcnt(0)
    address_tile3_load_A_5_0
    tile3_load_A_5_0
    tile3_read_A1_0_0
    tile3_read_A2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile3_read_A3_0_0
    s_waitcnt lgkmcnt(0)
    tile3_pub1_1_0
    tile3_accG0_0_0
    tile3_accG1_0_0
    tile3_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile3_read_A0_1_0
    tile3_accG3_0_0
    tile3_accG4_0_0
    tile3_accG5_0_0
    tile3_accG6_0_0
    tile3_accG7_0_0
    tile3_accG8_0_0
    tile3_accG9_0_0
    address_tile3_read_B0_4_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile3_read_B0_4_0
    tile3_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    tile3_read_B1_4_0
    tile3_accG11_0_0
    address_tile3_read_B2_3_0
    tile3_read_B2_3_0
    s_add_u32 s20, s20, 1
    s_cmp_eq_u32 s20, s18
    s_cselect_b32 s20, 0, s20
    s_sub_u32 s19, s19, 1
.endm
.macro end3_read_A1_0_0
    ds_load_b128 v[8:11], v48 offset:2304
    ds_load_b128 v[12:15], v145 offset:3328
.endm
.macro end3_read_A2_0_0
    ds_load_b128 v[16:19], v48 offset:2560
    ds_load_b128 v[20:23], v145 offset:3584
.endm
.macro end3_read_A3_0_0
    ds_load_b128 v[24:27], v48 offset:2816
    ds_load_b128 v[28:31], v145 offset:3840
.endm
.macro end3_accG0_0_0
    v_wmma_f32_16x16x16_f16 v[146:153], v[0:7], v[73:80], v[146:153]
.endm
.macro end3_accG1_0_0
    v_wmma_f32_16x16x16_f16 v[154:161], v[0:7], v[105:112], v[154:161]
.endm
.macro end3_accG2_0_0
    v_wmma_f32_16x16x16_f16 v[162:169], v[0:7], v[137:144], v[162:169]
.endm
.macro end3_accG3_0_0
    v_wmma_f32_16x16x16_f16 v[170:177], v[8:15], v[73:80], v[170:177]
.endm
.macro end3_accG4_0_0
    v_wmma_f32_16x16x16_f16 v[178:185], v[8:15], v[105:112], v[178:185]
.endm
.macro end3_accG5_0_0
    v_wmma_f32_16x16x16_f16 v[186:193], v[8:15], v[137:144], v[186:193]
.endm
.macro end3_accG6_0_0
    v_wmma_f32_16x16x16_f16 v[194:201], v[16:23], v[73:80], v[194:201]
.endm
.macro end3_accG7_0_0
    v_wmma_f32_16x16x16_f16 v[202:209], v[16:23], v[105:112], v[202:209]
.endm
.macro end3_accG8_0_0
    v_wmma_f32_16x16x16_f16 v[210:217], v[16:23], v[137:144], v[210:217]
.endm
.macro end3_accG9_0_0
    v_wmma_f32_16x16x16_f16 v[218:225], v[24:31], v[73:80], v[218:225]
.endm
.macro end3_accG10_0_0
    v_wmma_f32_16x16x16_f16 v[226:233], v[24:31], v[105:112], v[226:233]
.endm
.macro end3_accG11_0_0
    v_wmma_f32_16x16x16_f16 v[234:241], v[24:31], v[137:144], v[234:241]
.endm
.macro coreloop
    s_cmp_eq_u32 s19, 1
    s_cbranch_scc1 .Ltail0
.Lperiod:
    step_0
    s_cmp_eq_u32 s19, 1
    s_cbranch_scc1 .Ltail1
    step_1
    s_cmp_eq_u32 s19, 1
    s_cbranch_scc1 .Ltail2
    step_2
    s_cmp_eq_u32 s19, 1
    s_cbranch_scc1 .Ltail3
    step_3
    s_cmp_gt_u32 s19, 1
    s_cbranch_scc1 .Lperiod
.endm
.macro store_product
    s_waitcnt vmcnt(0) lgkmcnt(0)
    s_waitcnt_depctr depctr_va_vdst(0)
    v_mbcnt_lo_u32_b32 v0, -1, 0
    v_add_nc_u32 v0, s3, v0
    v_lshrrev_b32 v1, 5, v0
    v_mul_lo_u32 v2, 8, v1
    v_lshrrev_b32 v2, 5, v2
    v_mul_lo_u32 v3, 4, v2
    v_sub_nc_u32 v3, v1, v3
    v_mul_lo_u32 v2, 64, v2
    v_mul_lo_u32 v3, 48, v3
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
    global_store_b32 v6, v146, s[8:9] offset:0
    global_store_b32 v6, v154, s[8:9] offset:64
    global_store_b32 v6, v162, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v147, s[8:9] offset:0
    global_store_b32 v6, v155, s[8:9] offset:64
    global_store_b32 v6, v163, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v148, s[8:9] offset:0
    global_store_b32 v6, v156, s[8:9] offset:64
    global_store_b32 v6, v164, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v149, s[8:9] offset:0
    global_store_b32 v6, v157, s[8:9] offset:64
    global_store_b32 v6, v165, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v150, s[8:9] offset:0
    global_store_b32 v6, v158, s[8:9] offset:64
    global_store_b32 v6, v166, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v151, s[8:9] offset:0
    global_store_b32 v6, v159, s[8:9] offset:64
    global_store_b32 v6, v167, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v152, s[8:9] offset:0
    global_store_b32 v6, v160, s[8:9] offset:64
    global_store_b32 v6, v168, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v153, s[8:9] offset:0
    global_store_b32 v6, v161, s[8:9] offset:64
    global_store_b32 v6, v169, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v170, s[8:9] offset:0
    global_store_b32 v6, v178, s[8:9] offset:64
    global_store_b32 v6, v186, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v171, s[8:9] offset:0
    global_store_b32 v6, v179, s[8:9] offset:64
    global_store_b32 v6, v187, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v172, s[8:9] offset:0
    global_store_b32 v6, v180, s[8:9] offset:64
    global_store_b32 v6, v188, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v173, s[8:9] offset:0
    global_store_b32 v6, v181, s[8:9] offset:64
    global_store_b32 v6, v189, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v174, s[8:9] offset:0
    global_store_b32 v6, v182, s[8:9] offset:64
    global_store_b32 v6, v190, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v175, s[8:9] offset:0
    global_store_b32 v6, v183, s[8:9] offset:64
    global_store_b32 v6, v191, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v176, s[8:9] offset:0
    global_store_b32 v6, v184, s[8:9] offset:64
    global_store_b32 v6, v192, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v177, s[8:9] offset:0
    global_store_b32 v6, v185, s[8:9] offset:64
    global_store_b32 v6, v193, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v194, s[8:9] offset:0
    global_store_b32 v6, v202, s[8:9] offset:64
    global_store_b32 v6, v210, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v195, s[8:9] offset:0
    global_store_b32 v6, v203, s[8:9] offset:64
    global_store_b32 v6, v211, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v196, s[8:9] offset:0
    global_store_b32 v6, v204, s[8:9] offset:64
    global_store_b32 v6, v212, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v197, s[8:9] offset:0
    global_store_b32 v6, v205, s[8:9] offset:64
    global_store_b32 v6, v213, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v198, s[8:9] offset:0
    global_store_b32 v6, v206, s[8:9] offset:64
    global_store_b32 v6, v214, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v199, s[8:9] offset:0
    global_store_b32 v6, v207, s[8:9] offset:64
    global_store_b32 v6, v215, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v200, s[8:9] offset:0
    global_store_b32 v6, v208, s[8:9] offset:64
    global_store_b32 v6, v216, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v201, s[8:9] offset:0
    global_store_b32 v6, v209, s[8:9] offset:64
    global_store_b32 v6, v217, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v218, s[8:9] offset:0
    global_store_b32 v6, v226, s[8:9] offset:64
    global_store_b32 v6, v234, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v219, s[8:9] offset:0
    global_store_b32 v6, v227, s[8:9] offset:64
    global_store_b32 v6, v235, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v220, s[8:9] offset:0
    global_store_b32 v6, v228, s[8:9] offset:64
    global_store_b32 v6, v236, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v221, s[8:9] offset:0
    global_store_b32 v6, v229, s[8:9] offset:64
    global_store_b32 v6, v237, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v222, s[8:9] offset:0
    global_store_b32 v6, v230, s[8:9] offset:64
    global_store_b32 v6, v238, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v223, s[8:9] offset:0
    global_store_b32 v6, v231, s[8:9] offset:64
    global_store_b32 v6, v239, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v224, s[8:9] offset:0
    global_store_b32 v6, v232, s[8:9] offset:64
    global_store_b32 v6, v240, s[8:9] offset:128
    s_waitcnt_vscnt null, 0
    v_add_nc_u32 v6, s31, v6
    s_waitcnt_depctr depctr_va_vdst(0)
    global_store_b32 v6, v225, s[8:9] offset:0
    global_store_b32 v6, v233, s[8:9] offset:64
    global_store_b32 v6, v241, s[8:9] offset:128
.endm
.macro epilogue
.Ltail0:
    end0_read_A1_0_0
    end0_read_A2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    end0_read_A3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    end0_accG0_0_0
    end0_accG1_0_0
    end0_accG2_0_0
    end0_accG3_0_0
    end0_accG4_0_0
    end0_accG5_0_0
    end0_accG6_0_0
    end0_accG7_0_0
    end0_accG8_0_0
    end0_accG9_0_0
    end0_accG10_0_0
    end0_accG11_0_0
    s_branch .Lconsume
.Ltail1:
    end1_read_A1_0_0
    end1_read_A2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    end1_read_A3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    end1_accG0_0_0
    end1_accG1_0_0
    end1_accG2_0_0
    end1_accG3_0_0
    end1_accG4_0_0
    end1_accG5_0_0
    end1_accG6_0_0
    end1_accG7_0_0
    end1_accG8_0_0
    end1_accG9_0_0
    end1_accG10_0_0
    end1_accG11_0_0
    s_branch .Lconsume
.Ltail2:
    end2_read_A1_0_0
    end2_read_A2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    end2_read_A3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    end2_accG0_0_0
    end2_accG1_0_0
    end2_accG2_0_0
    end2_accG3_0_0
    end2_accG4_0_0
    end2_accG5_0_0
    end2_accG6_0_0
    end2_accG7_0_0
    end2_accG8_0_0
    end2_accG9_0_0
    end2_accG10_0_0
    end2_accG11_0_0
    s_branch .Lconsume
.Ltail3:
    end3_read_A1_0_0
    end3_read_A2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    end3_read_A3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    end3_accG0_0_0
    end3_accG1_0_0
    end3_accG2_0_0
    end3_accG3_0_0
    end3_accG4_0_0
    end3_accG5_0_0
    end3_accG6_0_0
    end3_accG7_0_0
    end3_accG8_0_0
    end3_accG9_0_0
    end3_accG10_0_0
    end3_accG11_0_0
    s_branch .Lconsume
.Lconsume:
    store_product
    s_waitcnt_vscnt null, 0
.endm

.text
.globl gemm_fp16_1tg_4wv_64Mx1_48Nx4_16K_2buff_auto_bfef6f45bf40a0c5
.type gemm_fp16_1tg_4wv_64Mx1_48Nx4_16K_2buff_auto_bfef6f45bf40a0c5,@function
.p2align 8
gemm_fp16_1tg_4wv_64Mx1_48Nx4_16K_2buff_auto_bfef6f45bf40a0c5:
    s_setreg_imm32_b32 hwreg(26, 0, 2), 2
    get_indices
    prologue
    coreloop
    epilogue
    s_endpgm
.Lend:
.size gemm_fp16_1tg_4wv_64Mx1_48Nx4_16K_2buff_auto_bfef6f45bf40a0c5, .Lend-gemm_fp16_1tg_4wv_64Mx1_48Nx4_16K_2buff_auto_bfef6f45bf40a0c5
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel gemm_fp16_1tg_4wv_64Mx1_48Nx4_16K_2buff_auto_bfef6f45bf40a0c5
    .amdhsa_group_segment_fixed_size LDS_BYTES
    .amdhsa_private_segment_fixed_size 0
    .amdhsa_kernarg_size 48
    .amdhsa_user_sgpr_kernarg_segment_ptr 1
    .amdhsa_system_sgpr_workgroup_id_x 1
    .amdhsa_system_vgpr_workitem_id 0
    .amdhsa_wavefront_size32 1
    .amdhsa_workgroup_processor_mode 1
    .amdhsa_next_free_vgpr VGPR_COUNT
    .amdhsa_next_free_sgpr SGPR_COUNT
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
    .name: gemm_fp16_1tg_4wv_64Mx1_48Nx4_16K_2buff_auto_bfef6f45bf40a0c5
    .symbol: gemm_fp16_1tg_4wv_64Mx1_48Nx4_16K_2buff_auto_bfef6f45bf40a0c5.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 48
    .group_segment_fixed_size: 4096
    .private_segment_fixed_size: 0
    .sgpr_count: 48
    .vgpr_count: 247
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [128, 1, 1]
    .max_flat_workgroup_size: 128
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
