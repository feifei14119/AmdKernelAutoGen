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
