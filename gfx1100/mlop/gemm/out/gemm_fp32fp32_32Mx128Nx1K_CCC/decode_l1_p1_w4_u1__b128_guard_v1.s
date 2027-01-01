.amdhsa_code_object_version 6
.text
.globl decode_l1_p1_w4_u1__b128_guard_v1
.type decode_l1_p1_w4_u1__b128_guard_v1,@function
.p2align 8
decode_l1_p1_w4_u1__b128_guard_v1:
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
    s_mov_b32 s50, 16384
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 512
    s_mov_b32 s47, 0x31004000
    s_cmp_lt_u32 s41, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s42, 128
    s_mov_b32 s43, 0x31004000
    s_mov_b32 s4, 0
    s_mov_b32 s6, 0
    s_mov_b32 s8, 0
    s_cmp_eq_u32 s12, 32
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s13, 128
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 1
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 1
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 128
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 128
    s_cbranch_scc0 .Lendpgm
    s_mov_b32 s10, s2
    s_mov_b32 s11, 0
    s_mul_i32 s18, s10, 16
    s_add_u32 s4, s4, s18
    s_mul_i32 s18, s10, 2048
    s_add_u32 s8, s8, s18
    s_lshl_b32 s18, s11, 2
    s_add_u32 s6, s6, s18
    s_add_u32 s8, s8, s18
    s_sub_u32 s18, s13, s11
    v_lshlrev_b32 v1, 2, v0
    v_cmp_lt_u32_e64 s19, v1, s18
    s_and_b32 exec_lo, exec_lo, s19
    s_cbranch_execz .Lendpgm
    v_lshlrev_b32 v1, 2, v1
    v_mov_b32 v2, 0
    s_sub_u32 s36, s13, s11
    s_lshr_b32 s36, s36, 2
    s_sub_u32 s36, s36, 1
    v_alignbit_b32 v14, v2, v2, 4
    v_cmp_gt_u32_e64 s34, v14, 0
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_load_b128 v[32:35], v2, s[40:43], s4 offen
    v_alignbit_b32 v14, v1, v1, 4
    v_cmp_gt_u32_e64 s34, v14, s36
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_load_b128 v[36:39], v1, s[44:47], s6 offen
    s_mov_b32 s20, 1
.Lcore:
    s_waitcnt vmcnt(0) lgkmcnt(0)
    v_mul_f32 v16, v32, v36
    v_mul_f32 v20, v33, v36
    v_mul_f32 v24, v34, v36
    v_mul_f32 v28, v35, v36
    v_mul_f32 v17, v32, v37
    v_mul_f32 v21, v33, v37
    v_mul_f32 v25, v34, v37
    v_mul_f32 v29, v35, v37
    v_mul_f32 v18, v32, v38
    v_mul_f32 v22, v33, v38
    v_mul_f32 v26, v34, v38
    v_mul_f32 v30, v35, v38
    v_mul_f32 v19, v32, v39
    v_mul_f32 v23, v33, v39
    v_mul_f32 v27, v34, v39
    v_mul_f32 v31, v35, v39
.Lreduce:
    v_alignbit_b32 v14, v1, v1, 4
    v_cmp_gt_u32_e64 s34, v14, s36
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[16:19], v1, s[48:51], s8 offen
    v_add_nc_u32 v1, 512, v1
    s_add_u32 s36, s36, 32
    v_alignbit_b32 v14, v1, v1, 4
    v_cmp_gt_u32_e64 s34, v14, s36
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[20:23], v1, s[48:51], s8 offen
    v_add_nc_u32 v1, 512, v1
    s_add_u32 s36, s36, 32
    v_alignbit_b32 v14, v1, v1, 4
    v_cmp_gt_u32_e64 s34, v14, s36
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[24:27], v1, s[48:51], s8 offen
    v_add_nc_u32 v1, 512, v1
    s_add_u32 s36, s36, 32
    v_alignbit_b32 v14, v1, v1, 4
    v_cmp_gt_u32_e64 s34, v14, s36
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[28:31], v1, s[48:51], s8 offen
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
.size decode_l1_p1_w4_u1__b128_guard_v1, .Lend-decode_l1_p1_w4_u1__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel decode_l1_p1_w4_u1__b128_guard_v1
.amdhsa_group_segment_fixed_size 0
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 56
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 40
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
    .name: decode_l1_p1_w4_u1__b128_guard_v1
    .symbol: decode_l1_p1_w4_u1__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 40
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [128, 1, 1]
    .max_flat_workgroup_size: 128
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
