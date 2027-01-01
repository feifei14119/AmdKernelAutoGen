.amdhsa_code_object_version 6
.text
.globl dense_2x1_w1x1_p8_direct__b128_guard_v1
.type dense_2x1_w1x1_p8_direct__b128_guard_v1,@function
.p2align 8
dense_2x1_w1x1_p8_direct__b128_guard_v1:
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
    s_mov_b32 s50, 458752
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 8716288
    s_mov_b32 s47, 0x31004000
    s_cmp_lt_u32 s41, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s42, 1245184
    s_mov_b32 s43, 0x31004000
    s_mov_b32 s4, 0
    s_mov_b32 s6, 0
    s_mov_b32 s8, 0
    s_cmp_eq_u32 s12, 128
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s13, 896
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 4864
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 4864
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 4864
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 896
    s_cbranch_scc0 .Lendpgm
    s_mul_hi_u32 s10, s2, 76695844
    s_mul_i32 s11, s10, 56
    s_sub_u32 s11, s2, s11
    s_cmp_ge_u32 s11, 56
    s_cselect_b32 s18, 1, 0
    s_add_u32 s10, s10, s18
    s_mul_i32 s11, s10, 56
    s_sub_u32 s11, s2, s11
    s_mul_i32 s10, s10, 32
    s_mul_i32 s11, s11, 16
    v_and_b32 v1, 31, v0
    v_lshrrev_b32 v2, 5, v0
    v_lshrrev_b32 v3, 0, v2
    v_and_b32 v4, 0, v2
    v_lshl_add_u32 v3, v3, 5, s10
    v_lshl_add_u32 v4, v4, 4, s11
    v_and_b32 v5, 15, v1
    v_lshrrev_b32 v6, 1, v5
    v_and_b32 v13, 1, v5
    v_lshl_add_u32 v6, v13, 3, v6
    v_add_nc_u32 v7, v5, v3
    v_add_nc_u32 v8, v6, v4
    v_add_nc_u32 v16, 0, v7
    v_mul_lo_u32 v16, 9728, v16
    v_add_nc_u32 v17, 16, v7
    v_mul_lo_u32 v17, 9728, v17
    v_add_nc_u32 v18, 0, v8
    v_mul_lo_u32 v18, 9728, v18
    v_lshrrev_b32 v13, 4, v1
    v_lshl_add_u32 v13, v13, 3, v4
    v_mul_lo_u32 v9, 896, v7
    v_add_nc_u32 v9, v13, v9
    v_lshlrev_b32 v9, 2, v9
    v_alignbit_b32 v14, v16, v16, 4
    v_cmp_gt_u32_e64 s34, v14, 77216
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v17, v17, 4
    v_cmp_gt_u32_e64 s34, v14, 77216
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v18, v18, 4
    v_cmp_gt_u32_e64 s34, v14, 544160
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_load_b128 v[51:54], v18, s[44:47], s6 offen offset:0
    buffer_load_b128 v[55:58], v18, s[44:47], s6 offen offset:16
    buffer_load_b128 v[35:38], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[39:42], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[43:46], v17, s[40:43], s4 offen offset:0
    buffer_load_b128 v[47:50], v17, s[40:43], s4 offen offset:16
    buffer_load_b128 v[75:78], v18, s[44:47], s6 offen offset:32
    buffer_load_b128 v[79:82], v18, s[44:47], s6 offen offset:48
    buffer_load_b128 v[59:62], v16, s[40:43], s4 offen offset:32
    buffer_load_b128 v[63:66], v16, s[40:43], s4 offen offset:48
    buffer_load_b128 v[67:70], v17, s[40:43], s4 offen offset:32
    buffer_load_b128 v[71:74], v17, s[40:43], s4 offen offset:48
    buffer_load_b128 v[99:102], v18, s[44:47], s6 offen offset:64
    buffer_load_b128 v[103:106], v18, s[44:47], s6 offen offset:80
    buffer_load_b128 v[83:86], v16, s[40:43], s4 offen offset:64
    buffer_load_b128 v[87:90], v16, s[40:43], s4 offen offset:80
    buffer_load_b128 v[91:94], v17, s[40:43], s4 offen offset:64
    buffer_load_b128 v[95:98], v17, s[40:43], s4 offen offset:80
    buffer_load_b128 v[123:126], v18, s[44:47], s6 offen offset:96
    buffer_load_b128 v[127:130], v18, s[44:47], s6 offen offset:112
    buffer_load_b128 v[107:110], v16, s[40:43], s4 offen offset:96
    buffer_load_b128 v[111:114], v16, s[40:43], s4 offen offset:112
    buffer_load_b128 v[115:118], v17, s[40:43], s4 offen offset:96
    buffer_load_b128 v[119:122], v17, s[40:43], s4 offen offset:112
    buffer_load_b128 v[147:150], v18, s[44:47], s6 offen offset:128
    buffer_load_b128 v[151:154], v18, s[44:47], s6 offen offset:144
    buffer_load_b128 v[131:134], v16, s[40:43], s4 offen offset:128
    buffer_load_b128 v[135:138], v16, s[40:43], s4 offen offset:144
    buffer_load_b128 v[139:142], v17, s[40:43], s4 offen offset:128
    buffer_load_b128 v[143:146], v17, s[40:43], s4 offen offset:144
    buffer_load_b128 v[171:174], v18, s[44:47], s6 offen offset:160
    buffer_load_b128 v[175:178], v18, s[44:47], s6 offen offset:176
    buffer_load_b128 v[155:158], v16, s[40:43], s4 offen offset:160
    buffer_load_b128 v[159:162], v16, s[40:43], s4 offen offset:176
    buffer_load_b128 v[163:166], v17, s[40:43], s4 offen offset:160
    buffer_load_b128 v[167:170], v17, s[40:43], s4 offen offset:176
    buffer_load_b128 v[195:198], v18, s[44:47], s6 offen offset:192
    buffer_load_b128 v[199:202], v18, s[44:47], s6 offen offset:208
    buffer_load_b128 v[179:182], v16, s[40:43], s4 offen offset:192
    buffer_load_b128 v[183:186], v16, s[40:43], s4 offen offset:208
    buffer_load_b128 v[187:190], v17, s[40:43], s4 offen offset:192
    buffer_load_b128 v[191:194], v17, s[40:43], s4 offen offset:208
    buffer_load_b128 v[219:222], v18, s[44:47], s6 offen offset:224
    buffer_load_b128 v[223:226], v18, s[44:47], s6 offen offset:240
    buffer_load_b128 v[203:206], v16, s[40:43], s4 offen offset:224
    buffer_load_b128 v[207:210], v16, s[40:43], s4 offen offset:240
    buffer_load_b128 v[211:214], v17, s[40:43], s4 offen offset:224
    buffer_load_b128 v[215:218], v17, s[40:43], s4 offen offset:240
    v_mov_b32 v19, 0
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
    s_mov_b32 s20, 38
.Lcore:
    s_sub_u32 s20, s20, 1
    s_cmp_eq_u32 s20, 0
    s_cbranch_scc1 .Ldrain
    s_add_u32 s4, s4, 256
    s_add_u32 s6, s6, 256
    s_waitcnt vmcnt(44)
    v_wmma_f32_16x16x16_f16 v[19:26], v[51:58], v[35:42], v[19:26]
    s_waitcnt vmcnt(42)
    v_wmma_f32_16x16x16_f16 v[27:34], v[51:58], v[43:50], v[27:34]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[51:54], v18, s[44:47], s6 offen offset:0
    buffer_load_b128 v[55:58], v18, s[44:47], s6 offen offset:16
    buffer_load_b128 v[35:38], v16, s[40:43], s4 offen offset:0
    buffer_load_b128 v[39:42], v16, s[40:43], s4 offen offset:16
    buffer_load_b128 v[43:46], v17, s[40:43], s4 offen offset:0
    buffer_load_b128 v[47:50], v17, s[40:43], s4 offen offset:16
    s_waitcnt vmcnt(44)
    v_wmma_f32_16x16x16_f16 v[19:26], v[75:82], v[59:66], v[19:26]
    s_waitcnt vmcnt(42)
    v_wmma_f32_16x16x16_f16 v[27:34], v[75:82], v[67:74], v[27:34]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[75:78], v18, s[44:47], s6 offen offset:32
    buffer_load_b128 v[79:82], v18, s[44:47], s6 offen offset:48
    buffer_load_b128 v[59:62], v16, s[40:43], s4 offen offset:32
    buffer_load_b128 v[63:66], v16, s[40:43], s4 offen offset:48
    buffer_load_b128 v[67:70], v17, s[40:43], s4 offen offset:32
    buffer_load_b128 v[71:74], v17, s[40:43], s4 offen offset:48
    s_waitcnt vmcnt(44)
    v_wmma_f32_16x16x16_f16 v[19:26], v[99:106], v[83:90], v[19:26]
    s_waitcnt vmcnt(42)
    v_wmma_f32_16x16x16_f16 v[27:34], v[99:106], v[91:98], v[27:34]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[99:102], v18, s[44:47], s6 offen offset:64
    buffer_load_b128 v[103:106], v18, s[44:47], s6 offen offset:80
    buffer_load_b128 v[83:86], v16, s[40:43], s4 offen offset:64
    buffer_load_b128 v[87:90], v16, s[40:43], s4 offen offset:80
    buffer_load_b128 v[91:94], v17, s[40:43], s4 offen offset:64
    buffer_load_b128 v[95:98], v17, s[40:43], s4 offen offset:80
    s_waitcnt vmcnt(44)
    v_wmma_f32_16x16x16_f16 v[19:26], v[123:130], v[107:114], v[19:26]
    s_waitcnt vmcnt(42)
    v_wmma_f32_16x16x16_f16 v[27:34], v[123:130], v[115:122], v[27:34]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[123:126], v18, s[44:47], s6 offen offset:96
    buffer_load_b128 v[127:130], v18, s[44:47], s6 offen offset:112
    buffer_load_b128 v[107:110], v16, s[40:43], s4 offen offset:96
    buffer_load_b128 v[111:114], v16, s[40:43], s4 offen offset:112
    buffer_load_b128 v[115:118], v17, s[40:43], s4 offen offset:96
    buffer_load_b128 v[119:122], v17, s[40:43], s4 offen offset:112
    s_waitcnt vmcnt(44)
    v_wmma_f32_16x16x16_f16 v[19:26], v[147:154], v[131:138], v[19:26]
    s_waitcnt vmcnt(42)
    v_wmma_f32_16x16x16_f16 v[27:34], v[147:154], v[139:146], v[27:34]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[147:150], v18, s[44:47], s6 offen offset:128
    buffer_load_b128 v[151:154], v18, s[44:47], s6 offen offset:144
    buffer_load_b128 v[131:134], v16, s[40:43], s4 offen offset:128
    buffer_load_b128 v[135:138], v16, s[40:43], s4 offen offset:144
    buffer_load_b128 v[139:142], v17, s[40:43], s4 offen offset:128
    buffer_load_b128 v[143:146], v17, s[40:43], s4 offen offset:144
    s_waitcnt vmcnt(44)
    v_wmma_f32_16x16x16_f16 v[19:26], v[171:178], v[155:162], v[19:26]
    s_waitcnt vmcnt(42)
    v_wmma_f32_16x16x16_f16 v[27:34], v[171:178], v[163:170], v[27:34]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[171:174], v18, s[44:47], s6 offen offset:160
    buffer_load_b128 v[175:178], v18, s[44:47], s6 offen offset:176
    buffer_load_b128 v[155:158], v16, s[40:43], s4 offen offset:160
    buffer_load_b128 v[159:162], v16, s[40:43], s4 offen offset:176
    buffer_load_b128 v[163:166], v17, s[40:43], s4 offen offset:160
    buffer_load_b128 v[167:170], v17, s[40:43], s4 offen offset:176
    s_waitcnt vmcnt(44)
    v_wmma_f32_16x16x16_f16 v[19:26], v[195:202], v[179:186], v[19:26]
    s_waitcnt vmcnt(42)
    v_wmma_f32_16x16x16_f16 v[27:34], v[195:202], v[187:194], v[27:34]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[195:198], v18, s[44:47], s6 offen offset:192
    buffer_load_b128 v[199:202], v18, s[44:47], s6 offen offset:208
    buffer_load_b128 v[179:182], v16, s[40:43], s4 offen offset:192
    buffer_load_b128 v[183:186], v16, s[40:43], s4 offen offset:208
    buffer_load_b128 v[187:190], v17, s[40:43], s4 offen offset:192
    buffer_load_b128 v[191:194], v17, s[40:43], s4 offen offset:208
    s_waitcnt vmcnt(44)
    v_wmma_f32_16x16x16_f16 v[19:26], v[219:226], v[203:210], v[19:26]
    s_waitcnt vmcnt(42)
    v_wmma_f32_16x16x16_f16 v[27:34], v[219:226], v[211:218], v[27:34]
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[219:222], v18, s[44:47], s6 offen offset:224
    buffer_load_b128 v[223:226], v18, s[44:47], s6 offen offset:240
    buffer_load_b128 v[203:206], v16, s[40:43], s4 offen offset:224
    buffer_load_b128 v[207:210], v16, s[40:43], s4 offen offset:240
    buffer_load_b128 v[211:214], v17, s[40:43], s4 offen offset:224
    buffer_load_b128 v[215:218], v17, s[40:43], s4 offen offset:240
    s_branch .Lcore
.Ldrain:
    s_waitcnt vmcnt(44)
    v_wmma_f32_16x16x16_f16 v[19:26], v[51:58], v[35:42], v[19:26]
    s_waitcnt vmcnt(42)
    v_wmma_f32_16x16x16_f16 v[27:34], v[51:58], v[43:50], v[27:34]
    s_waitcnt vmcnt(38)
    v_wmma_f32_16x16x16_f16 v[19:26], v[75:82], v[59:66], v[19:26]
    s_waitcnt vmcnt(36)
    v_wmma_f32_16x16x16_f16 v[27:34], v[75:82], v[67:74], v[27:34]
    s_waitcnt vmcnt(32)
    v_wmma_f32_16x16x16_f16 v[19:26], v[99:106], v[83:90], v[19:26]
    s_waitcnt vmcnt(30)
    v_wmma_f32_16x16x16_f16 v[27:34], v[99:106], v[91:98], v[27:34]
    s_waitcnt vmcnt(26)
    v_wmma_f32_16x16x16_f16 v[19:26], v[123:130], v[107:114], v[19:26]
    s_waitcnt vmcnt(24)
    v_wmma_f32_16x16x16_f16 v[27:34], v[123:130], v[115:122], v[27:34]
    s_waitcnt vmcnt(20)
    v_wmma_f32_16x16x16_f16 v[19:26], v[147:154], v[131:138], v[19:26]
    s_waitcnt vmcnt(18)
    v_wmma_f32_16x16x16_f16 v[27:34], v[147:154], v[139:146], v[27:34]
    s_waitcnt vmcnt(14)
    v_wmma_f32_16x16x16_f16 v[19:26], v[171:178], v[155:162], v[19:26]
    s_waitcnt vmcnt(12)
    v_wmma_f32_16x16x16_f16 v[27:34], v[171:178], v[163:170], v[27:34]
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_f16 v[19:26], v[195:202], v[179:186], v[19:26]
    s_waitcnt vmcnt(6)
    v_wmma_f32_16x16x16_f16 v[27:34], v[195:202], v[187:194], v[27:34]
    s_waitcnt vmcnt(2)
    v_wmma_f32_16x16x16_f16 v[19:26], v[219:226], v[203:210], v[19:26]
    s_waitcnt vmcnt(0)
    v_wmma_f32_16x16x16_f16 v[27:34], v[219:226], v[211:218], v[27:34]
.Lpublish:
    v_add_nc_u32 v13, 0, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 28670
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[19:22], v13, s[48:51], s8 offen
    buffer_store_b128 v[23:26], v13, s[48:51], s8 offen offset:16
    v_add_nc_u32 v13, 57344, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 28670
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[27:30], v13, s[48:51], s8 offen
    buffer_store_b128 v[31:34], v13, s[48:51], s8 offen offset:16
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
.size dense_2x1_w1x1_p8_direct__b128_guard_v1, .Lend-dense_2x1_w1x1_p8_direct__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel dense_2x1_w1x1_p8_direct__b128_guard_v1
.amdhsa_group_segment_fixed_size 0
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 56
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 227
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
    .name: dense_2x1_w1x1_p8_direct__b128_guard_v1
    .symbol: dense_2x1_w1x1_p8_direct__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 227
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [32, 1, 1]
    .max_flat_workgroup_size: 32
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
