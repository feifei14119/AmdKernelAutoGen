.amdhsa_code_object_version 6
.text
.globl dense_2x2_w1x1_p2_direct_sk64__b128_guard_v1
.type dense_2x2_w1x1_p2_direct_sk64__b128_guard_v1,@function
.p2align 8
dense_2x2_w1x1_p2_direct_sk64__b128_guard_v1:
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
    s_mov_b32 s50, 524288
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 33554432
    s_mov_b32 s47, 0x31004000
    s_cmp_lt_u32 s41, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s42, 2097152
    s_mov_b32 s43, 0x31004000
    s_mov_b32 s4, 0
    s_mov_b32 s6, 0
    s_mov_b32 s8, 0
    s_cmp_eq_u32 s12, 128
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s13, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 8192
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 8192
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 8192
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 2048
    s_cbranch_scc0 .Lendpgm
    s_lshr_b32 s10, s2, 6
    s_and_b32 s11, s2, 63
    s_mul_i32 s10, s10, 32
    s_mul_i32 s11, s11, 32
    s_lshr_b32 s4, s11, 5
    s_mul_i32 s4, s4, 128
    s_and_b32 s4, s4, 16383
    s_mov_b32 s6, s4
    v_and_b32 v1, 31, v0
    v_lshrrev_b32 v2, 5, v0
    v_lshrrev_b32 v3, 0, v2
    v_and_b32 v4, 0, v2
    v_lshl_add_u32 v3, v3, 5, s10
    v_lshl_add_u32 v4, v4, 5, s11
    v_and_b32 v5, 15, v1
    v_lshrrev_b32 v6, 1, v5
    v_and_b32 v13, 1, v5
    v_lshl_add_u32 v6, v13, 3, v6
    v_add_nc_u32 v7, v5, v3
    v_add_nc_u32 v8, v6, v4
    v_add_nc_u32 v16, 0, v7
    v_mul_lo_u32 v16, 16384, v16
    v_add_nc_u32 v17, 16, v7
    v_mul_lo_u32 v17, 16384, v17
    v_add_nc_u32 v18, 0, v8
    v_mul_lo_u32 v18, 16384, v18
    v_add_nc_u32 v19, 16, v8
    v_mul_lo_u32 v19, 16384, v19
    v_lshrrev_b32 v13, 4, v1
    v_lshl_add_u32 v13, v13, 3, v4
    v_mul_lo_u32 v9, 2048, v7
    v_add_nc_u32 v9, v13, v9
    v_lshlrev_b32 v9, 1, v9
    v_alignbit_b32 v14, v16, v16, 4
    v_cmp_gt_u32_e64 s34, v14, 130048
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v17, v17, 4
    v_cmp_gt_u32_e64 s34, v14, 130048
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v18, v18, 4
    v_cmp_gt_u32_e64 s34, v14, 2096128
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v19, v19, 4
    v_cmp_gt_u32_e64 s34, v14, 2096128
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
    s_mov_b32 s20, 256
.Lcore:
    s_add_u32 s4, s4, 32
    s_and_b32 s4, s4, 16383
    s_add_u32 s6, s6, 32
    s_and_b32 s6, s6, 16383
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
    v_wmma_f32_16x16x16_f16 v[20:27], v[68:75], v[52:59], v[20:27]
    v_wmma_f32_16x16x16_f16 v[36:43], v[68:75], v[60:67], v[36:43]
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_f16 v[28:35], v[76:83], v[52:59], v[28:35]
    v_wmma_f32_16x16x16_f16 v[44:51], v[76:83], v[60:67], v[44:51]
    s_sub_u32 s20, s20, 1
    s_cmp_eq_u32 s20, 0
    s_cbranch_scc1 .Ldrain
    s_add_u32 s4, s4, 32
    s_and_b32 s4, s4, 16383
    s_add_u32 s6, s6, 32
    s_and_b32 s6, s6, 16383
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
    v_wmma_f32_16x16x16_f16 v[20:27], v[100:107], v[84:91], v[20:27]
    v_wmma_f32_16x16x16_f16 v[36:43], v[100:107], v[92:99], v[36:43]
    s_waitcnt vmcnt(8)
    v_wmma_f32_16x16x16_f16 v[28:35], v[108:115], v[84:91], v[28:35]
    v_wmma_f32_16x16x16_f16 v[44:51], v[108:115], v[92:99], v[44:51]
    s_branch .Lcore
.Ldrain:
    s_waitcnt vmcnt(2)
    v_wmma_f32_16x16x16_f16 v[20:27], v[100:107], v[84:91], v[20:27]
    v_wmma_f32_16x16x16_f16 v[36:43], v[100:107], v[92:99], v[36:43]
    s_waitcnt vmcnt(0)
    v_wmma_f32_16x16x16_f16 v[28:35], v[108:115], v[84:91], v[28:35]
    v_wmma_f32_16x16x16_f16 v[44:51], v[108:115], v[92:99], v[44:51]
.Lpublish:
    v_cvt_f16_f32 v20, v20
    v_and_b32 v20, 0xffff, v20
    v_cvt_f16_f32 v21, v21
    v_and_b32 v21, 0xffff, v21
    v_cvt_f16_f32 v22, v22
    v_and_b32 v22, 0xffff, v22
    v_cvt_f16_f32 v23, v23
    v_and_b32 v23, 0xffff, v23
    v_cvt_f16_f32 v24, v24
    v_and_b32 v24, 0xffff, v24
    v_cvt_f16_f32 v25, v25
    v_and_b32 v25, 0xffff, v25
    v_cvt_f16_f32 v26, v26
    v_and_b32 v26, 0xffff, v26
    v_cvt_f16_f32 v27, v27
    v_and_b32 v27, 0xffff, v27
    v_lshl_or_b32 v20, v21, 16, v20
    v_lshl_or_b32 v21, v23, 16, v22
    v_lshl_or_b32 v22, v25, 16, v24
    v_lshl_or_b32 v23, v27, 16, v26
    v_add_nc_u32 v13, 0, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 32767
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[20:23], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v28, v28
    v_and_b32 v28, 0xffff, v28
    v_cvt_f16_f32 v29, v29
    v_and_b32 v29, 0xffff, v29
    v_cvt_f16_f32 v30, v30
    v_and_b32 v30, 0xffff, v30
    v_cvt_f16_f32 v31, v31
    v_and_b32 v31, 0xffff, v31
    v_cvt_f16_f32 v32, v32
    v_and_b32 v32, 0xffff, v32
    v_cvt_f16_f32 v33, v33
    v_and_b32 v33, 0xffff, v33
    v_cvt_f16_f32 v34, v34
    v_and_b32 v34, 0xffff, v34
    v_cvt_f16_f32 v35, v35
    v_and_b32 v35, 0xffff, v35
    v_lshl_or_b32 v28, v29, 16, v28
    v_lshl_or_b32 v29, v31, 16, v30
    v_lshl_or_b32 v30, v33, 16, v32
    v_lshl_or_b32 v31, v35, 16, v34
    v_add_nc_u32 v13, 32, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 32767
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[28:31], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v36, v36
    v_and_b32 v36, 0xffff, v36
    v_cvt_f16_f32 v37, v37
    v_and_b32 v37, 0xffff, v37
    v_cvt_f16_f32 v38, v38
    v_and_b32 v38, 0xffff, v38
    v_cvt_f16_f32 v39, v39
    v_and_b32 v39, 0xffff, v39
    v_cvt_f16_f32 v40, v40
    v_and_b32 v40, 0xffff, v40
    v_cvt_f16_f32 v41, v41
    v_and_b32 v41, 0xffff, v41
    v_cvt_f16_f32 v42, v42
    v_and_b32 v42, 0xffff, v42
    v_cvt_f16_f32 v43, v43
    v_and_b32 v43, 0xffff, v43
    v_lshl_or_b32 v36, v37, 16, v36
    v_lshl_or_b32 v37, v39, 16, v38
    v_lshl_or_b32 v38, v41, 16, v40
    v_lshl_or_b32 v39, v43, 16, v42
    v_add_nc_u32 v13, 65536, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 32767
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[36:39], v13, s[48:51], s8 offen
    v_cvt_f16_f32 v44, v44
    v_and_b32 v44, 0xffff, v44
    v_cvt_f16_f32 v45, v45
    v_and_b32 v45, 0xffff, v45
    v_cvt_f16_f32 v46, v46
    v_and_b32 v46, 0xffff, v46
    v_cvt_f16_f32 v47, v47
    v_and_b32 v47, 0xffff, v47
    v_cvt_f16_f32 v48, v48
    v_and_b32 v48, 0xffff, v48
    v_cvt_f16_f32 v49, v49
    v_and_b32 v49, 0xffff, v49
    v_cvt_f16_f32 v50, v50
    v_and_b32 v50, 0xffff, v50
    v_cvt_f16_f32 v51, v51
    v_and_b32 v51, 0xffff, v51
    v_lshl_or_b32 v44, v45, 16, v44
    v_lshl_or_b32 v45, v47, 16, v46
    v_lshl_or_b32 v46, v49, 16, v48
    v_lshl_or_b32 v47, v51, 16, v50
    v_add_nc_u32 v13, 65568, v9
    v_alignbit_b32 v14, v13, v13, 4
    v_cmp_gt_u32_e64 s34, v14, 32767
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
.size dense_2x2_w1x1_p2_direct_sk64__b128_guard_v1, .Lend-dense_2x2_w1x1_p2_direct_sk64__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel dense_2x2_w1x1_p2_direct_sk64__b128_guard_v1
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
    .name: dense_2x2_w1x1_p2_direct_sk64__b128_guard_v1
    .symbol: dense_2x2_w1x1_p2_direct_sk64__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 116
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [32, 1, 1]
    .max_flat_workgroup_size: 32
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
