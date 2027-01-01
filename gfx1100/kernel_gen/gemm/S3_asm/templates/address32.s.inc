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
