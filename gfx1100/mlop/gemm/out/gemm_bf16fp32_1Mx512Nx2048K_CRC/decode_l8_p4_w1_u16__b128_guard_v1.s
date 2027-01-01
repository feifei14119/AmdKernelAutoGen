.amdhsa_code_object_version 6
.text
.globl decode_l8_p4_w1_u16__b128_guard_v1
.type decode_l8_p4_w1_u16__b128_guard_v1,@function
.p2align 8
decode_l8_p4_w1_u16__b128_guard_v1:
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
    s_mov_b32 s50, 2048
    s_mov_b32 s51, 0x31004000
    s_cmp_lt_u32 s45, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s46, 2097152
    s_mov_b32 s47, 0x31004000
    s_cmp_lt_u32 s41, 65536
    s_cbranch_scc0 .Lbad_address
    s_mov_b32 s42, 4096
    s_mov_b32 s43, 0x31004000
    s_mov_b32 s4, 0
    s_mov_b32 s6, 0
    s_mov_b32 s8, 0
    s_cmp_eq_u32 s12, 1
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s13, 512
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s14, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s15, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s16, 2048
    s_cbranch_scc0 .Lendpgm
    s_cmp_eq_u32 s17, 512
    s_cbranch_scc0 .Lendpgm
    s_mul_i32 s11, s2, 4
    s_mul_i32 s18, s11, 4096
    s_add_u32 s6, s6, s18
    s_lshl_b32 s18, s11, 2
    s_add_u32 s8, s8, s18
    v_and_b32 v1, 7, v0
    v_lshlrev_b32 v1, 4, v1
    v_lshrrev_b32 v2, 3, v0
    v_lshlrev_b32 v10, 2, v2
    v_mul_lo_u32 v2, 4096, v2
    v_add_nc_u32 v2, v1, v2
    s_sub_u32 s36, s13, s11
    s_sub_u32 s35, s36, 1
    s_mul_i32 s35, s35, 256
    s_add_u32 s35, s35, 7
    s_lshr_b32 s36, s36, 2
    s_sub_u32 s36, s36, 1
    v_alignbit_b32 v14, v1, v1, 4
    v_cmp_gt_u32_e64 s34, v14, 7
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    v_alignbit_b32 v14, v2, v2, 4
    v_cmp_gt_u32_e64 s34, v14, s35
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_load_b128 v[24:27], v1, s[40:43], s4 offen offset:0
    buffer_load_b128 v[28:31], v2, s[44:47], s6 offen offset:0
    buffer_load_b128 v[32:35], v1, s[40:43], s4 offen offset:128
    buffer_load_b128 v[36:39], v2, s[44:47], s6 offen offset:128
    buffer_load_b128 v[40:43], v1, s[40:43], s4 offen offset:256
    buffer_load_b128 v[44:47], v2, s[44:47], s6 offen offset:256
    buffer_load_b128 v[48:51], v1, s[40:43], s4 offen offset:384
    buffer_load_b128 v[52:55], v2, s[44:47], s6 offen offset:384
    buffer_load_b128 v[56:59], v1, s[40:43], s4 offen offset:512
    buffer_load_b128 v[60:63], v2, s[44:47], s6 offen offset:512
    buffer_load_b128 v[64:67], v1, s[40:43], s4 offen offset:640
    buffer_load_b128 v[68:71], v2, s[44:47], s6 offen offset:640
    buffer_load_b128 v[72:75], v1, s[40:43], s4 offen offset:768
    buffer_load_b128 v[76:79], v2, s[44:47], s6 offen offset:768
    buffer_load_b128 v[80:83], v1, s[40:43], s4 offen offset:896
    buffer_load_b128 v[84:87], v2, s[44:47], s6 offen offset:896
    buffer_load_b128 v[88:91], v1, s[40:43], s4 offen offset:1024
    buffer_load_b128 v[92:95], v2, s[44:47], s6 offen offset:1024
    buffer_load_b128 v[96:99], v1, s[40:43], s4 offen offset:1152
    buffer_load_b128 v[100:103], v2, s[44:47], s6 offen offset:1152
    buffer_load_b128 v[104:107], v1, s[40:43], s4 offen offset:1280
    buffer_load_b128 v[108:111], v2, s[44:47], s6 offen offset:1280
    buffer_load_b128 v[112:115], v1, s[40:43], s4 offen offset:1408
    buffer_load_b128 v[116:119], v2, s[44:47], s6 offen offset:1408
    buffer_load_b128 v[120:123], v1, s[40:43], s4 offen offset:1536
    buffer_load_b128 v[124:127], v2, s[44:47], s6 offen offset:1536
    buffer_load_b128 v[128:131], v1, s[40:43], s4 offen offset:1664
    buffer_load_b128 v[132:135], v2, s[44:47], s6 offen offset:1664
    buffer_load_b128 v[136:139], v1, s[40:43], s4 offen offset:1792
    buffer_load_b128 v[140:143], v2, s[44:47], s6 offen offset:1792
    buffer_load_b128 v[144:147], v1, s[40:43], s4 offen offset:1920
    buffer_load_b128 v[148:151], v2, s[44:47], s6 offen offset:1920
    v_mov_b32 v16, 0
    v_mov_b32 v17, 0
    v_mov_b32 v18, 0
    v_mov_b32 v19, 0
    s_mov_b32 s20, 2
.Lcore:
    s_waitcnt vmcnt(30)
    v_dot2_f32_bf16 v16, v24, v28, v16
    v_dot2_f32_bf16 v17, v25, v29, v17
    v_dot2_f32_bf16 v18, v26, v30, v18
    v_dot2_f32_bf16 v19, v27, v31, v19
    s_waitcnt vmcnt(28)
    v_dot2_f32_bf16 v16, v32, v36, v16
    v_dot2_f32_bf16 v17, v33, v37, v17
    v_dot2_f32_bf16 v18, v34, v38, v18
    v_dot2_f32_bf16 v19, v35, v39, v19
    s_waitcnt vmcnt(26)
    v_dot2_f32_bf16 v16, v40, v44, v16
    v_dot2_f32_bf16 v17, v41, v45, v17
    v_dot2_f32_bf16 v18, v42, v46, v18
    v_dot2_f32_bf16 v19, v43, v47, v19
    s_waitcnt vmcnt(24)
    v_dot2_f32_bf16 v16, v48, v52, v16
    v_dot2_f32_bf16 v17, v49, v53, v17
    v_dot2_f32_bf16 v18, v50, v54, v18
    v_dot2_f32_bf16 v19, v51, v55, v19
    s_waitcnt vmcnt(22)
    v_dot2_f32_bf16 v16, v56, v60, v16
    v_dot2_f32_bf16 v17, v57, v61, v17
    v_dot2_f32_bf16 v18, v58, v62, v18
    v_dot2_f32_bf16 v19, v59, v63, v19
    s_waitcnt vmcnt(20)
    v_dot2_f32_bf16 v16, v64, v68, v16
    v_dot2_f32_bf16 v17, v65, v69, v17
    v_dot2_f32_bf16 v18, v66, v70, v18
    v_dot2_f32_bf16 v19, v67, v71, v19
    s_waitcnt vmcnt(18)
    v_dot2_f32_bf16 v16, v72, v76, v16
    v_dot2_f32_bf16 v17, v73, v77, v17
    v_dot2_f32_bf16 v18, v74, v78, v18
    v_dot2_f32_bf16 v19, v75, v79, v19
    s_waitcnt vmcnt(16)
    v_dot2_f32_bf16 v16, v80, v84, v16
    v_dot2_f32_bf16 v17, v81, v85, v17
    v_dot2_f32_bf16 v18, v82, v86, v18
    v_dot2_f32_bf16 v19, v83, v87, v19
    s_waitcnt vmcnt(14)
    v_dot2_f32_bf16 v16, v88, v92, v16
    v_dot2_f32_bf16 v17, v89, v93, v17
    v_dot2_f32_bf16 v18, v90, v94, v18
    v_dot2_f32_bf16 v19, v91, v95, v19
    s_waitcnt vmcnt(12)
    v_dot2_f32_bf16 v16, v96, v100, v16
    v_dot2_f32_bf16 v17, v97, v101, v17
    v_dot2_f32_bf16 v18, v98, v102, v18
    v_dot2_f32_bf16 v19, v99, v103, v19
    s_waitcnt vmcnt(10)
    v_dot2_f32_bf16 v16, v104, v108, v16
    v_dot2_f32_bf16 v17, v105, v109, v17
    v_dot2_f32_bf16 v18, v106, v110, v18
    v_dot2_f32_bf16 v19, v107, v111, v19
    s_waitcnt vmcnt(8)
    v_dot2_f32_bf16 v16, v112, v116, v16
    v_dot2_f32_bf16 v17, v113, v117, v17
    v_dot2_f32_bf16 v18, v114, v118, v18
    v_dot2_f32_bf16 v19, v115, v119, v19
    s_waitcnt vmcnt(6)
    v_dot2_f32_bf16 v16, v120, v124, v16
    v_dot2_f32_bf16 v17, v121, v125, v17
    v_dot2_f32_bf16 v18, v122, v126, v18
    v_dot2_f32_bf16 v19, v123, v127, v19
    s_waitcnt vmcnt(4)
    v_dot2_f32_bf16 v16, v128, v132, v16
    v_dot2_f32_bf16 v17, v129, v133, v17
    v_dot2_f32_bf16 v18, v130, v134, v18
    v_dot2_f32_bf16 v19, v131, v135, v19
    s_waitcnt vmcnt(2)
    v_dot2_f32_bf16 v16, v136, v140, v16
    v_dot2_f32_bf16 v17, v137, v141, v17
    v_dot2_f32_bf16 v18, v138, v142, v18
    v_dot2_f32_bf16 v19, v139, v143, v19
    s_waitcnt vmcnt(0)
    v_dot2_f32_bf16 v16, v144, v148, v16
    v_dot2_f32_bf16 v17, v145, v149, v17
    v_dot2_f32_bf16 v18, v146, v150, v18
    v_dot2_f32_bf16 v19, v147, v151, v19
    s_sub_u32 s20, s20, 1
    s_cmp_eq_u32 s20, 0
    s_cbranch_scc1 .Lreduce
    s_add_u32 s4, s4, 2048
    s_add_u32 s6, s6, 2048
    s_waitcnt_depctr depctr_va_vdst(0)
    buffer_load_b128 v[24:27], v1, s[40:43], s4 offen offset:0
    buffer_load_b128 v[28:31], v2, s[44:47], s6 offen offset:0
    buffer_load_b128 v[32:35], v1, s[40:43], s4 offen offset:128
    buffer_load_b128 v[36:39], v2, s[44:47], s6 offen offset:128
    buffer_load_b128 v[40:43], v1, s[40:43], s4 offen offset:256
    buffer_load_b128 v[44:47], v2, s[44:47], s6 offen offset:256
    buffer_load_b128 v[48:51], v1, s[40:43], s4 offen offset:384
    buffer_load_b128 v[52:55], v2, s[44:47], s6 offen offset:384
    buffer_load_b128 v[56:59], v1, s[40:43], s4 offen offset:512
    buffer_load_b128 v[60:63], v2, s[44:47], s6 offen offset:512
    buffer_load_b128 v[64:67], v1, s[40:43], s4 offen offset:640
    buffer_load_b128 v[68:71], v2, s[44:47], s6 offen offset:640
    buffer_load_b128 v[72:75], v1, s[40:43], s4 offen offset:768
    buffer_load_b128 v[76:79], v2, s[44:47], s6 offen offset:768
    buffer_load_b128 v[80:83], v1, s[40:43], s4 offen offset:896
    buffer_load_b128 v[84:87], v2, s[44:47], s6 offen offset:896
    buffer_load_b128 v[88:91], v1, s[40:43], s4 offen offset:1024
    buffer_load_b128 v[92:95], v2, s[44:47], s6 offen offset:1024
    buffer_load_b128 v[96:99], v1, s[40:43], s4 offen offset:1152
    buffer_load_b128 v[100:103], v2, s[44:47], s6 offen offset:1152
    buffer_load_b128 v[104:107], v1, s[40:43], s4 offen offset:1280
    buffer_load_b128 v[108:111], v2, s[44:47], s6 offen offset:1280
    buffer_load_b128 v[112:115], v1, s[40:43], s4 offen offset:1408
    buffer_load_b128 v[116:119], v2, s[44:47], s6 offen offset:1408
    buffer_load_b128 v[120:123], v1, s[40:43], s4 offen offset:1536
    buffer_load_b128 v[124:127], v2, s[44:47], s6 offen offset:1536
    buffer_load_b128 v[128:131], v1, s[40:43], s4 offen offset:1664
    buffer_load_b128 v[132:135], v2, s[44:47], s6 offen offset:1664
    buffer_load_b128 v[136:139], v1, s[40:43], s4 offen offset:1792
    buffer_load_b128 v[140:143], v2, s[44:47], s6 offen offset:1792
    buffer_load_b128 v[144:147], v1, s[40:43], s4 offen offset:1920
    buffer_load_b128 v[148:151], v2, s[44:47], s6 offen offset:1920
    s_branch .Lcore
.Lreduce:
    v_add_f32 v16, v16, v18
    v_add_f32 v17, v17, v19
    v_add_f32 v16, v16, v17
    v_add_f32_dpp v16, v16, v16 row_xmask:1 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v16, v16, v16 row_xmask:2 row_mask:0xf bank_mask:0xf
    v_add_f32_dpp v16, v16, v16 row_xmask:4 row_mask:0xf bank_mask:0xf
    v_readlane_b32 s24, v16, 0
    v_readlane_b32 s25, v16, 8
    v_readlane_b32 s26, v16, 16
    v_readlane_b32 s27, v16, 24
    s_and_b32 exec_lo, exec_lo, 0x1
    v_mov_b32 v16, s24
    v_mov_b32 v17, s25
    v_mov_b32 v18, s26
    v_mov_b32 v19, s27
    v_alignbit_b32 v14, v10, v10, 4
    v_cmp_gt_u32_e64 s34, v14, s36
    s_waitcnt_depctr depctr_va_vdst(0)
    s_cmp_lg_u32 s34, 0
    s_cbranch_scc1 .Lbad_address
    buffer_store_b128 v[16:19], v10, s[48:51], s8 offen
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
.size decode_l8_p4_w1_u16__b128_guard_v1, .Lend-decode_l8_p4_w1_u16__b128_guard_v1
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel decode_l8_p4_w1_u16__b128_guard_v1
.amdhsa_group_segment_fixed_size 0
.amdhsa_private_segment_fixed_size 0
.amdhsa_kernarg_size 56
.amdhsa_user_sgpr_kernarg_segment_ptr 1
.amdhsa_system_sgpr_workgroup_id_x 1
.amdhsa_system_vgpr_workitem_id 0
.amdhsa_wavefront_size32 1
.amdhsa_workgroup_processor_mode 1
.amdhsa_next_free_vgpr 152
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
    .name: decode_l8_p4_w1_u16__b128_guard_v1
    .symbol: decode_l8_p4_w1_u16__b128_guard_v1.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 56
    .group_segment_fixed_size: 0
    .private_segment_fixed_size: 0
    .sgpr_count: 56
    .vgpr_count: 152
    .sgpr_spill_count: 0
    .vgpr_spill_count: 0
    .wavefront_size: 32
    .reqd_workgroup_size: [32, 1, 1]
    .max_flat_workgroup_size: 32
    .workgroup_processor_mode: 1
...
.end_amdgpu_metadata
