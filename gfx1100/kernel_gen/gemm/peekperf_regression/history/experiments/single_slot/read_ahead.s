// gfx1100 wave32. C[row,col] = sum_k A[row,k] * B[col,k] (FP16 rcr, FP32 C).
// s_df15df7e47cd45a6: BK=32, 1 LDS TileK slot (12288 B), 2 VGPR copy slots, 2 VGPR K16 fragment sets.
// Reference order: O0 R1 LA LB C0 O1 F C1 WA WB P R2. Full tiles (M%96==0, N%96==0, K%32==0, lda/ldb%8==0).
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
.set SGPR_COUNT,  32

.set v_tid,        0
.set v_lane_col,   1
.set v_half,       2
.set v_wave,       3
.set v_wave_row,   4
.set v_wave_col,   5
.set v_copy_row,   6
.set v_pack,       7
.set v_global_a,   8
.set v_global_b,  11
.set v_store_a,   14
.set v_read_a,    15
.set v_read_b,    19
.set v_tmp0,      23
.set v_tmp1,      24
.set v_c_addr,    25
.set v_store_b,   26
.set v_copy_a,    32
.set v_copy_b,    56
.set v_frag0,     80
.set v_frag1,    128
.set v_acc,      176
.set VGPR_COUNT, 248

.set ARG_A,          0
.set ARG_C,         16
.set ARG_N,         28
.set ARG_K,         32
.set TILE_MN,       96
.set WAVE_MN,       48
.set PACK_BYTES,    16
.set PACK_PLANE,    TILE_MN*PACK_BYTES
.set OPERAND_BYTES, 4*PACK_PLANE
.set LDS_BYTES,     2*OPERAND_BYTES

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
    s_lshr_b32 s[s_cols], s[s_n], 5
    s_mul_i32 s[s_cols], s[s_cols], 0xaaaaaaab
    divmod_u32 s_block_row, s_block_col, s_tg, s_cols
    s_mul_i32 s[s_block_row], s[s_block_row], TILE_MN
    s_mul_i32 s[s_block_col], s[s_block_col], TILE_MN

    s_lshr_b32 s[s_tiles], s[s_k], 5
    s_lshl_b32 s[s_byte_k], s[s_tg], 1
    divmod_u32 s_unused_q, s_pos, s_byte_k, s_tiles

    v_and_b32 v[v_lane_col], 15, v[v_tid]
    v_bfe_u32 v[v_half], v[v_tid], 4, 1
    v_lshrrev_b32 v[v_wave], 5, v[v_tid]
    v_lshrrev_b32 v[v_wave_row], 1, v[v_wave]
    v_and_b32 v[v_wave_col], 1, v[v_wave]
    v_mul_lo_u32 v[v_wave_row], WAVE_MN, v[v_wave_row]
    v_mul_lo_u32 v[v_wave_col], WAVE_MN, v[v_wave_col]
    v_lshrrev_b32 v[v_copy_row], 2, v[v_tid]
    v_and_b32 v[v_pack], 3, v[v_tid]
.endm

// ======================================================================
// 地址计算函数
// ======================================================================

.macro init_global_offsets out, origin, ld
    v_add_nc_u32 v[v_tmp0], s[\origin], v[v_copy_row]
    v_lshlrev_b32 v[v_tmp1], 4, v[v_pack]
    .irp i,0,1,2
        v_add_nc_u32 v[\out+\i], 32*\i, v[v_tmp0]
        v_mul_lo_u32 v[\out+\i], s[\ld], v[\out+\i]
        v_lshl_add_u32 v[\out+\i], v[\out+\i], 1, v[v_tmp1]
    .endr
.endm

.macro addr_global_a_offsets
    init_global_offsets v_global_a, s_block_row, s_lda
.endm

.macro addr_global_b_offsets
    init_global_offsets v_global_b, s_block_col, s_ldb
.endm

.macro addr_global_tile_offset
    s_lshl_b32 s[s_byte_k], s[s_pos], 6
.endm

.macro addr_global_a
    s_add_u32 s[s_tile_a], s[s_a], s[s_byte_k]
    s_addc_u32 s[s_tile_a+1], s[s_a+1], 0
.endm

.macro addr_global_b
    s_add_u32 s[s_tile_b], s[s_b], s[s_byte_k]
    s_addc_u32 s[s_tile_b+1], s[s_b+1], 0
.endm

.macro addr_lds_store_a
    v_lshlrev_b32 v[v_tmp0], 1, v[v_pack]
    v_xor_b32 v[v_store_a], v[v_copy_row], v[v_tmp0]
    v_lshlrev_b32 v[v_store_a], 4, v[v_store_a]
    v_mul_lo_u32 v[v_tmp0], PACK_PLANE, v[v_pack]
    v_add_nc_u32 v[v_store_a], v[v_store_a], v[v_tmp0]
.endm

.macro addr_lds_store_b
    v_add_nc_u32 v[v_store_b], OPERAND_BYTES, v[v_store_a]
.endm

.macro init_lds_read_offsets out, wave_origin, operand_offset
    v_add_nc_u32 v[v_tmp0], v[\wave_origin], v[v_lane_col]
    .irp q,0,1,2,3
        v_xor_b32 v[\out+\q], 2*\q, v[v_tmp0]
        v_lshlrev_b32 v[\out+\q], 4, v[\out+\q]
        v_add_nc_u32 v[\out+\q], \operand_offset+\q*PACK_PLANE, v[\out+\q]
    .endr
.endm

.macro addr_lds_load_a
    init_lds_read_offsets v_read_a, v_wave_row, 0
.endm

.macro addr_lds_load_b
    init_lds_read_offsets v_read_b, v_wave_col, OPERAND_BYTES
.endm

.macro addr_lds_disp out, extra_rows
    .set \out, (\extra_rows)*PACK_BYTES
.endm

.macro addr_global_c
    v_add_nc_u32 v[v_tmp0], s[s_block_row], v[v_wave_row]
    v_add_nc_u32 v[v_tmp0], v[v_tmp0], v[v_half]
    v_mul_lo_u32 v[v_tmp0], s[s_ldc], v[v_tmp0]
    v_add_nc_u32 v[v_tmp1], s[s_block_col], v[v_wave_col]
    v_add_nc_u32 v[v_tmp1], v[v_tmp1], v[v_lane_col]
    v_add_nc_u32 v[v_c_addr], v[v_tmp0], v[v_tmp1]
    v_lshlrev_b32 v[v_c_addr], 2, v[v_c_addr]
    s_lshl_b32 s[s_c_step], s[s_ldc], 3
.endm

.macro addr_global_c_tile_disp out, tile_col
    .set \out, \tile_col*16*4
.endm

.macro advance_addr_global_c
    v_add_nc_u32 v[v_c_addr], s[s_c_step], v[v_c_addr]
.endm

// ======================================================================
// 数据读写
// ======================================================================

.macro load_global_a dst, addr
    global_load_b128 v[\dst:\dst+3], v[\addr], s[s_tile_a:s_tile_a+1]
.endm

.macro load_global_b dst, addr
    global_load_b128 v[\dst:\dst+3], v[\addr], s[s_tile_b:s_tile_b+1]
.endm

.macro store_lds_a src, disp
    ds_store_b128 v[v_store_a], v[\src:\src+3] offset:\disp
.endm

.macro store_lds_b src, disp
    ds_store_b128 v[v_store_b], v[\src:\src+3] offset:\disp
.endm

.macro load_lds_a dst, q, disp
    ds_load_b128 v[\dst:\dst+3], v[v_read_a+\q] offset:\disp
.endm

.macro load_lds_b dst, q, disp
    ds_load_b128 v[\dst:\dst+3], v[v_read_b+\q] offset:\disp
.endm

.macro store_global_c src, disp
    global_store_b32 v[v_c_addr], v[\src], s[s_c:s_c+1] offset:\disp
.endm

.macro prefetch_tile slot
    addr_global_tile_offset
    addr_global_a
    addr_global_b
    .irp i,0,1,2
        load_global_a v_copy_a+12*\slot+4*\i, v_global_a+\i
    .endr
    .irp i,0,1,2
        load_global_b v_copy_b+12*\slot+4*\i, v_global_b+\i
    .endr
.endm

.macro publish_a slot
    .irp i,0,1,2
        addr_lds_disp .Lwa\@, 32*\i
        store_lds_a v_copy_a+12*\slot+4*\i, .Lwa\@
    .endr
.endm

.macro publish_b slot
    .irp i,0,1,2
        addr_lds_disp .Lwb\@, 32*\i
        store_lds_b v_copy_b+12*\slot+4*\i, .Lwb\@
    .endr
.endm

.macro read_k16 frag, first_pack
    .irp i,0,1,2
        addr_lds_disp .Lra\@, 16*\i
        .irp h,0,1
            load_lds_a \frag+8*\i+4*\h, \first_pack+\h, .Lra\@
        .endr
    .endr
    .irp i,0,1,2
        addr_lds_disp .Lrb\@, 16*\i
        .irp h,0,1
            load_lds_b \frag+24+8*\i+4*\h, \first_pack+\h, .Lrb\@
        .endr
    .endr
.endm

.macro store_c_tile
    addr_global_c
    .irp i,0,1,2
        .irp e,0,1,2,3,4,5,6,7
            .irp j,0,1,2
                addr_global_c_tile_disp .Lc_disp\@, \j
                store_global_c v_acc+8*(3*\i+\j)+\e, .Lc_disp\@
            .endr
            .if 8*\i+\e < 23
                advance_addr_global_c
            .endif
        .endr
    .endr
.endm

// ======================================================================
// 计算函数
// ======================================================================

.macro compute_k16 frag
    .irp idx,0,1,2,3,4,5,6,7,8
        .set .Li\@, \idx / 3
        .set .Lj\@, \idx % 3
        .set .Lacc\@, v_acc + 8*\idx
        .set .La\@, \frag + 8*.Li\@
        .set .Lb\@, \frag + 24 + 8*.Lj\@
        v_wmma_f32_16x16x16_f16 v[.Lacc\@:.Lacc\@+7], v[.La\@:.La\@+7], v[.Lb\@:.Lb\@+7], v[.Lacc\@:.Lacc\@+7]
    .endr
.endm

// ======================================================================
// 循环控制函数 (O0 R1 LA LB C0 O1 F C1 WA WB P R2)
// ======================================================================

.macro advance_pos
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
.endm

.macro prologue
    addr_global_a_offsets
    addr_global_b_offsets
    addr_lds_store_a
    addr_lds_store_b
    addr_lds_load_a
    addr_lds_load_b
    .irp tile,0,1,2,3,4,5,6,7,8
        .irp e,0,1,2,3,4,5,6,7
            v_mov_b32 v[v_acc+8*\tile+\e], 0
        .endr
    .endr

    s_mov_b32 s[s_left], s[s_tiles]
    prefetch_tile 0
    s_cmp_gt_u32 s[s_tiles], 1
    s_cbranch_scc0 .Lpro_single\@

    advance_pos
    prefetch_tile 1
    s_waitcnt vmcnt(9)
    publish_a 0
    s_waitcnt vmcnt(6)
    publish_b 0
    s_branch .Lpro_pub\@

.Lpro_single\@:
    s_waitcnt vmcnt(3)
    publish_a 0
    s_waitcnt vmcnt(0)
    publish_b 0

.Lpro_pub\@:
    s_waitcnt lgkmcnt(0)
    s_barrier
    read_k16 v_frag0, 0
.endm

.macro step slot_cur, slot_next, done
    s_waitcnt lgkmcnt(0)
    read_k16 v_frag1, 2
    s_cmp_gt_u32 s[s_left], 2
    s_cbranch_scc0 .Lno_prefetch\@
    advance_pos
    prefetch_tile \slot_cur
.Lno_prefetch\@:
    compute_k16 v_frag0
    s_waitcnt lgkmcnt(0)
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail\@
    s_barrier
    s_cmp_gt_u32 s[s_left], 2
    s_cbranch_scc1 .Lw_steady\@
    s_waitcnt vmcnt(3)
    publish_a \slot_next
    s_waitcnt vmcnt(0)
    publish_b \slot_next
    s_branch .Lpub\@
.Lw_steady\@:
    s_waitcnt vmcnt(9)
    publish_a \slot_next
    s_waitcnt vmcnt(6)
    publish_b \slot_next
.Lpub\@:
    s_waitcnt lgkmcnt(0)
    s_barrier
    compute_k16 v_frag1
    read_k16 v_frag0, 0
    s_sub_u32 s[s_left], s[s_left], 1
    s_branch .Lstep_next\@

.Ltail\@:
    compute_k16 v_frag1
    s_branch \done
.Lstep_next\@:
.endm

.macro read_k16_A frag, first_pack
    .irp i,0,1,2
        addr_lds_disp .Lra\@, 16*\i
        .irp h,0,1
            load_lds_a \frag+8*\i+4*\h, \first_pack+\h, .Lra\@
        .endr
    .endr
.endm
.macro read_k16_B frag, first_pack
    .irp i,0,1,2
        addr_lds_disp .Lrb\@, 16*\i
        .irp h,0,1
            load_lds_b \frag+24+8*\i+4*\h, \first_pack+\h, .Lrb\@
        .endr
    .endr
.endm

.macro step_L1_0 slot_cur, slot_next, done
    s_waitcnt lgkmcnt(0)
    read_k16 v_frag1, 2
    s_cmp_gt_u32 s[s_left], 2
    s_cbranch_scc0 .Lno_prefetch\@
    advance_pos
    prefetch_tile \slot_cur
.Lno_prefetch\@:
    compute_k16 v_frag0
    s_waitcnt lgkmcnt(0)
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail\@
    s_barrier
    s_cmp_gt_u32 s[s_left], 2
    s_cbranch_scc1 .Lw_steady\@
    s_waitcnt vmcnt(3)
    publish_a \slot_next
    s_waitcnt vmcnt(0)
    publish_b \slot_next
    s_branch .Lpub\@
.Lw_steady\@:
    s_waitcnt vmcnt(9)
    publish_a \slot_next
    s_waitcnt vmcnt(6)
    publish_b \slot_next
.Lpub\@:
    s_waitcnt lgkmcnt(0)
    s_barrier
    read_k16_A v_frag0, 0
    read_k16_B v_frag0, 0
    compute_k16 v_frag1
    s_sub_u32 s[s_left], s[s_left], 1
    s_branch .Lstep_next\@

.Ltail\@:
    compute_k16 v_frag1
    s_branch \done
.Lstep_next\@:
.endm

.macro coreloop
.Lpair\@:
    step_L1_0 0, 1, .Ldone\@
    step_L1_0 1, 0, .Ldone\@
    s_branch .Lpair\@
.Ldone\@:
.endm

.macro epilogue
    store_c_tile
    s_waitcnt_vscnt null, 0
.endm

// ======================================================================
// 主函数
// ======================================================================

.text
.globl gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_1buff_auto_df15df7e47cd45a6
.type gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_1buff_auto_df15df7e47cd45a6,@function
.p2align 8
gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_1buff_auto_df15df7e47cd45a6:
    load_kernargs
    s_waitcnt lgkmcnt(0)
    get_indices
    prologue
    coreloop
    epilogue
    s_endpgm
.Lend:
.size gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_1buff_auto_df15df7e47cd45a6, .Lend-gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_1buff_auto_df15df7e47cd45a6

.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_1buff_auto_df15df7e47cd45a6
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
    .name: gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_1buff_auto_df15df7e47cd45a6
    .symbol: gemm_fp16_1tg_4wv_48Mx2_48Nx2_32K_1buff_auto_df15df7e47cd45a6.kd
    .kernarg_segment_align: 8
    .kernarg_segment_size: 48
    .group_segment_fixed_size: 12288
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
