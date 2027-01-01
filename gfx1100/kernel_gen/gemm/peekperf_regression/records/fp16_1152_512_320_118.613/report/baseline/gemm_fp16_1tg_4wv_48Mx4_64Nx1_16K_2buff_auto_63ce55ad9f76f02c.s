// Frozen Design s_63ce55ad9f76f02c · FP16 A[M,K] × B[N,K] → FP32 C[M,N]
// 4 × 1 waves per TG, 3 × 4 output fragments per wave.
// Physical rotation: 12 TileK. Packed sides: none.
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

.set s_first,     3    // First workitem of this wave; retained through writeback.
.set s_m,        11    // M,N become panel byte strides after indexing if packed.
.set s_panel,    22    // s22:23 shared by successive A and B global reads.
.set s_cols,     26    // Fast-axis tile count.
.set s_divisor,  27    // s27:29 division scratch, dead after indexing.
.set s_bit,      28
.set s_half,     29
.set s_unused_q, 30
.set s_c_step,   31    // C row pair stride in bytes.
.set s_tmp,      32    // Stagger, then TileK wrap.
.set s_stride_a, 33    // Optional panel row translations in bytes.
.set s_stride_b, 34
.set s_pair0,    32    // Epilogue aliases of s32:34.
.set s_pair1,    33
.set s_c_skip,   34
.set SGPR_COUNT, 48
.set ARG_A, 0
.set ARG_C, 16
.set ARG_M, 24
.set ARG_N, 28
.set ARG_K, 32

// v0:7 are scratch before operand fill and after the final consume.
.set v_tid,       0
.set v_wave,      1
.set v_wave_row,  2
.set v_wave_col,  3
.set v_lane_col,  4
.set v_pack_id,   4
.set v_pack_row,  5
.set v_pack_k,    6
.set v_tmp,       7
.set v_half,      5
.set v_c_addr,    6
.set v_c_other,   7

// Vector writeback aliases, live only after final operand consumption.
.set s_c_band,    31    // Byte stride between consecutive vector store bands.
.set s_c_row,     32    // Logical row fragment, then byte displacement.
.set s_c_col,     33    // Logical column fragment.
.set s_c_flip,    34    // Wave parity when fragment exchange is enabled.
.set v_c_slice,    1    // Wave LDS byte base, replaces wave ID.
.set v_c_origin,   2    // Lane vector offset in the first logical fragment.
.set v_c_lane,     4
.set v_c_publish,  5    // LDS write byte offset.
.set v_c_reload,   6    // LDS read byte offset.
.set v_c_vector,   7    // Current global store byte offset.

// Each live K16 operand occupies eight VGPRs. Copy packs occupy four.
.set v_frag_a_0, 0  // v0:31
.set v_frag_a_1, 32  // v32:63
.set v_frag_a_2, 64  // v64:95
.set v_frag_b_0, 97  // v97:104
.set v_frag_b_1, 105  // v105:112
.set v_frag_b_2, 113  // v113:120
.set v_frag_b_3, 121  // v121:128
.set v_copy_b, 129  // v129:152
// Persistent byte offsets, one per physical address owner.
.set v_global_a_0, 96
.set v_global_a_1, 153
.set v_global_a_2, 250
.set v_read_b_0, 251
.set v_read_b_1, 252
.set v_global_b_0, 253
.set v_store_b_0, 254
.set v_acc, 154  // v154:249, [M repeat][N repeat][8 FP32]
.set VGPR_COUNT, 255
.set TILE_M, 192
.set TILE_N, 64
.set TILE_K, 16
.set LDS_BYTES, 8192

// ======================================================================
// 辅助函数
// ======================================================================

// s_karg points at the nine-argument ABI. Wait for LGKM before using the loaded SGPRs.
.macro load_kernargs
    s_load_b32 s[s_m], s[s_karg:s_karg+1], ARG_M
    s_load_b128 s[s_a:s_b+1], s[s_karg:s_karg+1], ARG_A
    s_load_b64  s[s_c:s_c+1], s[s_karg:s_karg+1], ARG_C
    s_load_b32  s[s_n], s[s_karg:s_karg+1], ARG_N
    s_load_b128 s[s_k:s_ldc], s[s_karg:s_karg+1], ARG_K
.endm

// Unsigned num / denom → q, rem. Clobbers s_divisor, s_bit, s_half and SCC.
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



// v_tid → wave ID, row/column origins and lane modulo 16.
.macro wave_indices
    v_lshrrev_b32 v[v_wave], 5, v[v_tid]
    v_mul_lo_u32 v[v_wave_row], 8, v[v_wave]
    v_lshrrev_b32 v[v_wave_row], 3, v[v_wave_row]
    v_mul_lo_u32 v[v_wave_col], 1, v[v_wave_row]
    v_sub_nc_u32 v[v_wave_col], v[v_wave], v[v_wave_col]
    v_mul_lo_u32 v[v_wave_row], 48, v[v_wave_row]
    v_mul_lo_u32 v[v_wave_col], 64, v[v_wave_col]
    v_and_b32 v[v_lane_col], 15, v[v_tid]
.endm

// TG and thread ID → block origins, K rotation and fragment rows.
.macro get_indices
    // Linear TG is N-fast. Wave columns vary fastest.
    s_lshr_b32 s[s_cols], s[s_n], 6
    s_mul_i32 s[s_cols], s[s_cols], 0x1
    divmod_u32 s_block_row, s_block_col, s_tg, s_cols
    s_mul_i32 s[s_block_row], s[s_block_row], TILE_M
    s_mul_i32 s[s_block_col], s[s_block_col], TILE_N
    s_lshr_b32 s[s_tiles], s[s_k], 4
    s_mul_i32 s[s_tiles], s[s_tiles], 0x1
    s_mov_b32 s[s_left], s[s_tiles]
    s_mov_b32 s[s_pos], 0
    v_readfirstlane_b32 s[s_first], v[v_tid]
    wave_indices
    v_add_nc_u32 v[v_wave_row], v[v_wave_row], v[v_lane_col]
    v_add_nc_u32 v[v_wave_col], v[v_wave_col], v[v_lane_col]
.endm

// ======================================================================
// 地址计算函数
// ======================================================================
// Global and LDS byte offsets from TG origins and lane indices. LD in elements.

.macro addr_global_a_offsets
    v_add_nc_u32 v[v_global_a_0], s[s_block_row], v[v_wave_row]
    v_add_nc_u32 v[v_global_a_0], 0, v[v_global_a_0]
    v_mul_lo_u32 v[v_global_a_0], s[s_lda], v[v_global_a_0]
    v_lshlrev_b32 v[v_global_a_0], 1, v[v_global_a_0]
    v_add_nc_u32 v[v_global_a_1], s[s_block_row], v[v_wave_row]
    v_add_nc_u32 v[v_global_a_1], 16, v[v_global_a_1]
    v_mul_lo_u32 v[v_global_a_1], s[s_lda], v[v_global_a_1]
    v_lshlrev_b32 v[v_global_a_1], 1, v[v_global_a_1]
    v_add_nc_u32 v[v_global_a_2], s[s_block_row], v[v_wave_row]
    v_add_nc_u32 v[v_global_a_2], 32, v[v_global_a_2]
    v_mul_lo_u32 v[v_global_a_2], s[s_lda], v[v_global_a_2]
    v_lshlrev_b32 v[v_global_a_2], 1, v[v_global_a_2]
.endm

.macro addr_lds_load_b
    v_xor_b32 v[v_read_b_0], 0, v[v_wave_col]
    v_lshlrev_b32 v[v_read_b_0], 4, v[v_read_b_0]
    v_xor_b32 v[v_read_b_1], 4, v[v_wave_col]
    v_lshlrev_b32 v[v_read_b_1], 4, v[v_read_b_1]
.endm

.macro addr_pack_b_0
    v_add_nc_u32 v[v_pack_id], 0, v[v_tid]
    v_mul_lo_u32 v[v_pack_row], 128, v[v_pack_id]
    v_lshrrev_b32 v[v_pack_row], 8, v[v_pack_row]
    v_mul_lo_u32 v[v_pack_k], 2, v[v_pack_row]
    v_sub_nc_u32 v[v_pack_k], v[v_pack_id], v[v_pack_k]
.endm

.macro addr_global_b_offset_0
    v_and_b32 v[v_tmp], 1, v[v_pack_row]
    v_and_b32 v[v_pack_id], 15, v[v_pack_row]
    v_lshrrev_b32 v[v_pack_id], 1, v[v_pack_id]
    v_lshl_add_u32 v[v_pack_id], v[v_tmp], 3, v[v_pack_id]
    v_and_b32 v[v_tmp], -16, v[v_pack_row]
    v_add_nc_u32 v[v_pack_id], v[v_pack_id], v[v_tmp]
    v_add_nc_u32 v[v_global_b_0], s[s_block_col], v[v_pack_id]
    v_mul_lo_u32 v[v_global_b_0], s[s_ldb], v[v_global_b_0]
    v_lshlrev_b32 v[v_tmp], 4, v[v_pack_k]
    v_lshl_add_u32 v[v_global_b_0], v[v_global_b_0], 1, v[v_tmp]
.endm

.macro addr_lds_store_b_0
    v_mul_lo_u32 v[v_tmp], 4, v[v_pack_k]
    v_and_b32 v[v_tmp], 7, v[v_tmp]
    v_xor_b32 v[v_pack_row], v[v_pack_row], v[v_tmp]
    v_mul_lo_u32 v[v_pack_k], 64, v[v_pack_k]
    v_add_nc_u32 v[v_store_b_0], v[v_pack_row], v[v_pack_k]
    v_lshlrev_b32 v[v_store_b_0], 4, v[v_store_b_0]
.endm

// A base + physical TileK displacement → s_panel. Reuses s_byte_k and s_tmp.
.macro addr_global_a delta
    // Clamp unused lookahead at the last logical tile, then wrap physical K.
    s_cmp_gt_u32 s[s_left], \delta
    s_cselect_b32 s[s_byte_k], \delta, 0
    s_add_u32 s[s_byte_k], s[s_byte_k], s[s_pos]
    s_cmp_ge_u32 s[s_byte_k], s[s_tiles]
    s_cselect_b32 s[s_tmp], s[s_tiles], 0
    s_sub_u32 s[s_byte_k], s[s_byte_k], s[s_tmp]
    s_mul_i32 s[s_byte_k], s[s_byte_k], 32
    s_add_u32 s[s_panel], s[s_a], s[s_byte_k]
    s_addc_u32 s[s_panel+1], s[s_a+1], 0
.endm

// B base + physical TileK displacement → s_panel. Reuses s_byte_k and s_tmp.
.macro addr_global_b delta
    // Clamp unused lookahead at the last logical tile, then wrap physical K.
    s_cmp_gt_u32 s[s_left], \delta
    s_cselect_b32 s[s_byte_k], \delta, 0
    s_add_u32 s[s_byte_k], s[s_byte_k], s[s_pos]
    s_cmp_ge_u32 s[s_byte_k], s[s_tiles]
    s_cselect_b32 s[s_tmp], s[s_tiles], 0
    s_sub_u32 s[s_byte_k], s[s_byte_k], s[s_tmp]
    s_mul_i32 s[s_byte_k], s[s_byte_k], 32
    s_add_u32 s[s_panel], s[s_b], s[s_byte_k]
    s_addc_u32 s[s_panel+1], s[s_b+1], 0
.endm

// Row L%16, columns 8*(L/16)..+7. Two consecutive B128 vectors per lane.
.macro addr_lds_store_c
    v_and_b32 v[v_c_publish], 15, v[v_c_lane]
    v_lshl_add_u32 v[v_c_publish], v[v_c_publish], 6, v[v_c_slice]
    v_lshrrev_b32 v[v_c_vector], 4, v[v_c_lane]
    v_lshl_add_u32 v[v_c_publish], v[v_c_vector], 5, v[v_c_publish]
.endm

// Each lane reads 4 FP32s per 512-byte band.
.macro addr_lds_load_c
    v_lshl_add_u32 v[v_c_reload], v[v_c_lane], 4, v[v_c_slice]
.endm

// Each wave owns 2048 bytes: 2 compact slots, 64 bytes per row.
.macro addr_global_c
    v_mbcnt_lo_u32_b32 v[v_tid], -1, 0
    v_add_nc_u32 v[v_tid], s[s_first], v[v_tid]
    wave_indices
    v_and_b32 v[v_c_lane], 31, v[v_tid]
    v_lshlrev_b32 v[v_c_slice], 11, v[v_wave]
    addr_lds_store_c
    addr_lds_load_c
    // Lane L starts at row L/4, column 4*(L%4).
    v_add_nc_u32 v[v_wave_row], s[s_block_row], v[v_wave_row]
    v_lshrrev_b32 v[v_c_vector], 2, v[v_c_lane]
    v_add_nc_u32 v[v_wave_row], v[v_c_vector], v[v_wave_row]
    v_mul_lo_u32 v[v_wave_row], s[s_ldc], v[v_wave_row]
    v_add_nc_u32 v[v_wave_col], s[s_block_col], v[v_wave_col]
    v_and_b32 v[v_c_vector], 3, v[v_c_lane]
    v_lshl_add_u32 v[v_wave_col], v[v_c_vector], 2, v[v_wave_col]
    v_add_nc_u32 v[v_c_origin], v[v_wave_row], v[v_wave_col]
    v_lshlrev_b32 v[v_c_origin], 2, v[v_c_origin]
    s_lshl_b32 s[s_c_band], s[s_ldc], 5
.endm

// Undo any odd-wave exchange. Each fragment step is 16 FP32s along M or N.
.macro addr_c_fragment i, j
    s_mov_b32 s[s_c_row], \i
    s_mov_b32 s[s_c_col], \j
    s_mul_i32 s[s_c_row], s[s_c_row], s[s_ldc]
    s_add_u32 s[s_c_row], s[s_c_row], s[s_c_col]
    s_lshl_b32 s[s_c_row], s[s_c_row], 6
    v_add_nc_u32 v[v_c_vector], s[s_c_row], v[v_c_origin]
.endm

// Advance 8 rows in C after the previous store retires.
.macro advance_c_band
    v_add_nc_u32 v[v_c_vector], s[s_c_band], v[v_c_vector]
.endm

// ======================================================================
// 数据读写
// ======================================================================
// Issue transfers using byte displacements. The caller owns completion waits.

// Direct A: read a K8 half of a live operand from the current panel.
.macro load_global_a dst, addr, disp
    global_load_b128 v[\dst:\dst+3], v[\addr], s[s_panel:s_panel+1] offset:\disp
.endm

// Staged B: global panel → copy VGPRs → LDS → K16 fragment halves.
.macro load_global_b dst, addr
    global_load_b128 v[\dst:\dst+3], v[\addr], s[s_panel:s_panel+1]
.endm

.macro store_lds_b src, addr, disp
    ds_store_b128 v[\addr], v[\src:\src+3] offset:\disp
.endm

.macro load_lds_b dst, addr, disp
    ds_load_b128 v[\dst:\dst+3], v[\addr] offset:\disp
.endm

// Two adjacent K8 global packs → consecutive halves of dst.
.macro read_k16_a dst, addr, off_lo, off_hi
    load_global_a \dst, \addr, \off_lo
    load_global_a \dst+4, \addr, \off_hi
.endm

// Two XOR-packed LDS planes → consecutive halves of dst.
.macro read_k16_b dst, lo, hi, off_lo, off_hi
    load_lds_b \dst, \lo, \off_lo
    load_lds_b \dst+4, \hi, \off_hi
.endm

// Publish N16 slot 0 without accumulator moves.
.macro store_lds_c_0 src
    ds_store_b128 v[v_c_publish], v[\src+0:\src+3] offset:0
    ds_store_b128 v[v_c_publish], v[\src+4:\src+7] offset:16
.endm

// Reload 2 bands into the retired fragment's eight registers.
.macro load_lds_c_0 dst
    ds_load_b128 v[\dst+0:\dst+0+3], v[v_c_reload] offset:0
    ds_load_b128 v[\dst+4:\dst+4+3], v[v_c_reload] offset:512
.endm

// Publish N16 slot 1 without accumulator moves.
.macro store_lds_c_1 src
    ds_store_b128 v[v_c_publish], v[\src+0:\src+3] offset:1024
    ds_store_b128 v[v_c_publish], v[\src+4:\src+7] offset:1040
.endm

// Reload 2 bands into the retired fragment's eight registers.
.macro load_lds_c_1 dst
    ds_load_b128 v[\dst+0:\dst+0+3], v[v_c_reload] offset:1024
    ds_load_b128 v[\dst+4:\dst+4+3], v[v_c_reload] offset:1536
.endm

// Each lane writes 16 aligned bytes to C.
.macro store_global_c src
    global_store_b128 v[v_c_vector], v[\src:\src+3], s[s_c:s_c+1]
.endm

// Drain each transfer before reusing its storage or address. No other wave reads this slice.
.macro store_c_fragment src, i, j
    addr_c_fragment \i, \j
    s_waitcnt_depctr depctr_va_vdst(0)
    store_global_c \src+0
    s_waitcnt_vscnt null, 0
    advance_c_band
    s_waitcnt_depctr depctr_va_vdst(0)
    store_global_c \src+4
    s_waitcnt_vscnt null, 0
.endm

// Pipeline 12 stripes across 2 slots.
.macro store_c_tile
    // Tick 0 W stripe 0
    s_waitcnt_depctr depctr_va_vdst(0)
    store_lds_c_0 v_acc+0
    // Tick 1 W stripe 1
    s_waitcnt lgkmcnt(0)
    store_lds_c_1 v_acc+8
    // Tick 1 R stripe 0
    load_lds_c_0 v_acc+0
    // Tick 2 W stripe 2
    s_waitcnt lgkmcnt(0)
    store_lds_c_0 v_acc+16
    // Tick 2 R stripe 1
    load_lds_c_1 v_acc+8
    // Tick 2 S stripe 0
    store_c_fragment v_acc+0, 0, 0
    // Tick 3 W stripe 3
    s_waitcnt lgkmcnt(0)
    store_lds_c_1 v_acc+24
    // Tick 3 R stripe 2
    load_lds_c_0 v_acc+16
    // Tick 3 S stripe 1
    store_c_fragment v_acc+8, 0, 1
    // Tick 4 W stripe 4
    s_waitcnt lgkmcnt(0)
    store_lds_c_0 v_acc+32
    // Tick 4 R stripe 3
    load_lds_c_1 v_acc+24
    // Tick 4 S stripe 2
    store_c_fragment v_acc+16, 0, 2
    // Tick 5 W stripe 5
    s_waitcnt lgkmcnt(0)
    store_lds_c_1 v_acc+40
    // Tick 5 R stripe 4
    load_lds_c_0 v_acc+32
    // Tick 5 S stripe 3
    store_c_fragment v_acc+24, 0, 3
    // Tick 6 W stripe 6
    s_waitcnt lgkmcnt(0)
    store_lds_c_0 v_acc+48
    // Tick 6 R stripe 5
    load_lds_c_1 v_acc+40
    // Tick 6 S stripe 4
    store_c_fragment v_acc+32, 1, 0
    // Tick 7 W stripe 7
    s_waitcnt lgkmcnt(0)
    store_lds_c_1 v_acc+56
    // Tick 7 R stripe 6
    load_lds_c_0 v_acc+48
    // Tick 7 S stripe 5
    store_c_fragment v_acc+40, 1, 1
    // Tick 8 W stripe 8
    s_waitcnt lgkmcnt(0)
    store_lds_c_0 v_acc+64
    // Tick 8 R stripe 7
    load_lds_c_1 v_acc+56
    // Tick 8 S stripe 6
    store_c_fragment v_acc+48, 1, 2
    // Tick 9 W stripe 9
    s_waitcnt lgkmcnt(0)
    store_lds_c_1 v_acc+72
    // Tick 9 R stripe 8
    load_lds_c_0 v_acc+64
    // Tick 9 S stripe 7
    store_c_fragment v_acc+56, 1, 3
    // Tick 10 W stripe 10
    s_waitcnt lgkmcnt(0)
    store_lds_c_0 v_acc+80
    // Tick 10 R stripe 9
    load_lds_c_1 v_acc+72
    // Tick 10 S stripe 8
    store_c_fragment v_acc+64, 2, 0
    // Tick 11 W stripe 11
    s_waitcnt lgkmcnt(0)
    store_lds_c_1 v_acc+88
    // Tick 11 R stripe 10
    load_lds_c_0 v_acc+80
    // Tick 11 S stripe 9
    store_c_fragment v_acc+72, 2, 1
    // Tick 12 R stripe 11
    s_waitcnt lgkmcnt(0)
    load_lds_c_1 v_acc+88
    // Tick 12 S stripe 10
    store_c_fragment v_acc+80, 2, 2
    // Tick 13 S stripe 11
    s_waitcnt lgkmcnt(0)
    store_c_fragment v_acc+88, 2, 3
.endm

// ======================================================================
// 计算函数
// ======================================================================
// Each K16 consumes A and B fragments and updates FP32 accumulators in place.

// Compute C^T = B^T A^T. Each lane owns eight consecutive FP32 columns.
.macro compute_k16 dst, a, b
    v_wmma_f32_16x16x16_f16 v[\dst:\dst+7], v[\b:\b+7], v[\a:\a+7], v[\dst:\dst+7]
.endm

.macro clear_accumulators
    .irp i,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74,75,76,77,78,79,80,81,82,83,84,85,86,87,88,89,90,91,92,93,94,95
        v_mov_b32 v[v_acc+\i], 0
    .endr
.endm

// ======================================================================
// 循环控制函数
// ======================================================================
// Fill, rotate and drain. A barrier publishes LDS writes before consumption.

.macro prologue
    // Fill address owners before issuing the first loads.
    addr_global_a_offsets
    addr_lds_load_b
    addr_pack_b_0
    addr_global_b_offset_0
    addr_lds_store_b_0
    addr_global_b 0
    s_waitcnt_depctr depctr_va_vdst(0)
    load_global_b v_copy_b+0, v_global_b_0  // @event fill_load_B_0_0
    addr_global_b 1
    load_global_b v_copy_b+4, v_global_b_0  // @event fill_load_B_1_0
    addr_global_b 2
    load_global_b v_copy_b+8, v_global_b_0  // @event fill_load_B_2_0
    addr_global_a 0
    read_k16_a v_frag_a_0+0, v_global_a_0, 0, 16  // @event fill_read_A0_0_0
    read_k16_a v_frag_a_1+0, v_global_a_1, 0, 16  // @event fill_read_A1_0_0
    addr_global_b 3
    load_global_b v_copy_b+12, v_global_b_0  // @event fill_load_B_3_0
    addr_global_a 1
    read_k16_a v_frag_a_0+8, v_global_a_0, 0, 16  // @event fill_read_A0_1_0
    read_k16_a v_frag_a_1+8, v_global_a_1, 0, 16  // @event fill_read_A1_1_0
    addr_global_a 0
    read_k16_a v_frag_a_2+0, v_global_a_2, 0, 16  // @event fill_read_A2_0_0
    addr_global_b 4
    load_global_b v_copy_b+16, v_global_b_0  // @event fill_load_B_4_0
    addr_global_a 2
    read_k16_a v_frag_a_0+16, v_global_a_0, 0, 16  // @event fill_read_A0_2_0
    read_k16_a v_frag_a_1+16, v_global_a_1, 0, 16  // @event fill_read_A1_2_0
    addr_global_a 1
    read_k16_a v_frag_a_2+8, v_global_a_2, 0, 16  // @event fill_read_A2_1_0
    addr_global_b 5
    load_global_b v_copy_b+20, v_global_b_0  // @event fill_load_B_5_0
    clear_accumulators  // @event fill_zero_0_0
    s_waitcnt vmcnt(21)
    store_lds_b v_copy_b+0, v_store_b_0, 0  // @event fill_write_B_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event fill_pub1_0_0
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 0, 1024  // @event fill_read_B0_0_0
    addr_global_a 3
    read_k16_a v_frag_a_0+24, v_global_a_0, 0, 16  // @event fill_read_A0_3_0
    read_k16_a v_frag_a_1+24, v_global_a_1, 0, 16  // @event fill_read_A1_3_0
    addr_global_a 2
    read_k16_a v_frag_a_2+16, v_global_a_2, 0, 16  // @event fill_read_A2_2_0
    // Retire accumulator clears once before the loop back edge.
    s_waitcnt_depctr depctr_va_vdst(0)
.endm

.macro step_0
    // Rotate TileK 0. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+0, v_global_b_0  // @event tile0_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+4, v_store_b_0, 2048  // @event tile0_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event tile0_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event tile0_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event tile0_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile0_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+0, v_frag_b_0+0  // @event tile0_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+0, v_frag_b_0+0  // @event tile0_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+0, v_frag_b_0+0  // @event tile0_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 2048, 3072  // @event tile0_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+0, v_frag_b_1+0  // @event tile0_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+0, v_frag_b_1+0  // @event tile0_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+0, v_frag_b_1+0  // @event tile0_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+0, v_frag_b_2+0  // @event tile0_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+0, v_frag_b_2+0  // @event tile0_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+0, v_frag_b_2+0  // @event tile0_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+0, v_frag_b_3+0  // @event tile0_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+0, v_global_a_0, 0, 16  // @event tile0_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+0, v_frag_b_3+0  // @event tile0_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+0, v_global_a_1, 0, 16  // @event tile0_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+0, v_frag_b_3+0  // @event tile0_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+24, v_global_a_2, 0, 16  // @event tile0_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

.macro step_1
    // Rotate TileK 1. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+4, v_global_b_0  // @event tile1_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+8, v_store_b_0, 0  // @event tile1_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event tile1_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event tile1_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event tile1_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile1_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+8, v_frag_b_0+0  // @event tile1_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+8, v_frag_b_0+0  // @event tile1_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+8, v_frag_b_0+0  // @event tile1_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 0, 1024  // @event tile1_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+8, v_frag_b_1+0  // @event tile1_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+8, v_frag_b_1+0  // @event tile1_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+8, v_frag_b_1+0  // @event tile1_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+8, v_frag_b_2+0  // @event tile1_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+8, v_frag_b_2+0  // @event tile1_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+8, v_frag_b_2+0  // @event tile1_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+8, v_frag_b_3+0  // @event tile1_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+8, v_global_a_0, 0, 16  // @event tile1_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+8, v_frag_b_3+0  // @event tile1_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+8, v_global_a_1, 0, 16  // @event tile1_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+8, v_frag_b_3+0  // @event tile1_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+0, v_global_a_2, 0, 16  // @event tile1_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

.macro step_2
    // Rotate TileK 2. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+8, v_global_b_0  // @event tile2_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+12, v_store_b_0, 2048  // @event tile2_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event tile2_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event tile2_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event tile2_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile2_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+16, v_frag_b_0+0  // @event tile2_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+16, v_frag_b_0+0  // @event tile2_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+16, v_frag_b_0+0  // @event tile2_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 2048, 3072  // @event tile2_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+16, v_frag_b_1+0  // @event tile2_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+16, v_frag_b_1+0  // @event tile2_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+16, v_frag_b_1+0  // @event tile2_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+16, v_frag_b_2+0  // @event tile2_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+16, v_frag_b_2+0  // @event tile2_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+16, v_frag_b_2+0  // @event tile2_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+16, v_frag_b_3+0  // @event tile2_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+16, v_global_a_0, 0, 16  // @event tile2_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+16, v_frag_b_3+0  // @event tile2_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+16, v_global_a_1, 0, 16  // @event tile2_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+16, v_frag_b_3+0  // @event tile2_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+8, v_global_a_2, 0, 16  // @event tile2_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

.macro step_3
    // Rotate TileK 3. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+12, v_global_b_0  // @event tile3_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+16, v_store_b_0, 0  // @event tile3_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event tile3_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event tile3_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event tile3_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile3_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+24, v_frag_b_0+0  // @event tile3_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+24, v_frag_b_0+0  // @event tile3_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+24, v_frag_b_0+0  // @event tile3_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 0, 1024  // @event tile3_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+24, v_frag_b_1+0  // @event tile3_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+24, v_frag_b_1+0  // @event tile3_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+24, v_frag_b_1+0  // @event tile3_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+24, v_frag_b_2+0  // @event tile3_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+24, v_frag_b_2+0  // @event tile3_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+24, v_frag_b_2+0  // @event tile3_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+24, v_frag_b_3+0  // @event tile3_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+24, v_global_a_0, 0, 16  // @event tile3_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+24, v_frag_b_3+0  // @event tile3_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+24, v_global_a_1, 0, 16  // @event tile3_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+24, v_frag_b_3+0  // @event tile3_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+16, v_global_a_2, 0, 16  // @event tile3_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

.macro step_4
    // Rotate TileK 4. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+16, v_global_b_0  // @event tile4_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+20, v_store_b_0, 2048  // @event tile4_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event tile4_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event tile4_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event tile4_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile4_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+0, v_frag_b_0+0  // @event tile4_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+0, v_frag_b_0+0  // @event tile4_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+0, v_frag_b_0+0  // @event tile4_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 2048, 3072  // @event tile4_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+0, v_frag_b_1+0  // @event tile4_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+0, v_frag_b_1+0  // @event tile4_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+0, v_frag_b_1+0  // @event tile4_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+0, v_frag_b_2+0  // @event tile4_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+0, v_frag_b_2+0  // @event tile4_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+0, v_frag_b_2+0  // @event tile4_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+0, v_frag_b_3+0  // @event tile4_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+0, v_global_a_0, 0, 16  // @event tile4_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+0, v_frag_b_3+0  // @event tile4_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+0, v_global_a_1, 0, 16  // @event tile4_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+0, v_frag_b_3+0  // @event tile4_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+24, v_global_a_2, 0, 16  // @event tile4_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

.macro step_5
    // Rotate TileK 5. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+20, v_global_b_0  // @event tile5_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+0, v_store_b_0, 0  // @event tile5_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event tile5_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event tile5_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event tile5_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile5_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+8, v_frag_b_0+0  // @event tile5_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+8, v_frag_b_0+0  // @event tile5_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+8, v_frag_b_0+0  // @event tile5_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 0, 1024  // @event tile5_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+8, v_frag_b_1+0  // @event tile5_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+8, v_frag_b_1+0  // @event tile5_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+8, v_frag_b_1+0  // @event tile5_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+8, v_frag_b_2+0  // @event tile5_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+8, v_frag_b_2+0  // @event tile5_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+8, v_frag_b_2+0  // @event tile5_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+8, v_frag_b_3+0  // @event tile5_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+8, v_global_a_0, 0, 16  // @event tile5_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+8, v_frag_b_3+0  // @event tile5_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+8, v_global_a_1, 0, 16  // @event tile5_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+8, v_frag_b_3+0  // @event tile5_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+0, v_global_a_2, 0, 16  // @event tile5_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

.macro step_6
    // Rotate TileK 6. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+0, v_global_b_0  // @event tile6_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+4, v_store_b_0, 2048  // @event tile6_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event tile6_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event tile6_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event tile6_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile6_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+16, v_frag_b_0+0  // @event tile6_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+16, v_frag_b_0+0  // @event tile6_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+16, v_frag_b_0+0  // @event tile6_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 2048, 3072  // @event tile6_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+16, v_frag_b_1+0  // @event tile6_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+16, v_frag_b_1+0  // @event tile6_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+16, v_frag_b_1+0  // @event tile6_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+16, v_frag_b_2+0  // @event tile6_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+16, v_frag_b_2+0  // @event tile6_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+16, v_frag_b_2+0  // @event tile6_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+16, v_frag_b_3+0  // @event tile6_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+16, v_global_a_0, 0, 16  // @event tile6_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+16, v_frag_b_3+0  // @event tile6_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+16, v_global_a_1, 0, 16  // @event tile6_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+16, v_frag_b_3+0  // @event tile6_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+8, v_global_a_2, 0, 16  // @event tile6_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

.macro step_7
    // Rotate TileK 7. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+4, v_global_b_0  // @event tile7_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+8, v_store_b_0, 0  // @event tile7_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event tile7_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event tile7_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event tile7_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile7_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+24, v_frag_b_0+0  // @event tile7_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+24, v_frag_b_0+0  // @event tile7_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+24, v_frag_b_0+0  // @event tile7_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 0, 1024  // @event tile7_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+24, v_frag_b_1+0  // @event tile7_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+24, v_frag_b_1+0  // @event tile7_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+24, v_frag_b_1+0  // @event tile7_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+24, v_frag_b_2+0  // @event tile7_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+24, v_frag_b_2+0  // @event tile7_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+24, v_frag_b_2+0  // @event tile7_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+24, v_frag_b_3+0  // @event tile7_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+24, v_global_a_0, 0, 16  // @event tile7_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+24, v_frag_b_3+0  // @event tile7_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+24, v_global_a_1, 0, 16  // @event tile7_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+24, v_frag_b_3+0  // @event tile7_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+16, v_global_a_2, 0, 16  // @event tile7_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

.macro step_8
    // Rotate TileK 8. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+8, v_global_b_0  // @event tile8_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+12, v_store_b_0, 2048  // @event tile8_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event tile8_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event tile8_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event tile8_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile8_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+0, v_frag_b_0+0  // @event tile8_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+0, v_frag_b_0+0  // @event tile8_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+0, v_frag_b_0+0  // @event tile8_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 2048, 3072  // @event tile8_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+0, v_frag_b_1+0  // @event tile8_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+0, v_frag_b_1+0  // @event tile8_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+0, v_frag_b_1+0  // @event tile8_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+0, v_frag_b_2+0  // @event tile8_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+0, v_frag_b_2+0  // @event tile8_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+0, v_frag_b_2+0  // @event tile8_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+0, v_frag_b_3+0  // @event tile8_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+0, v_global_a_0, 0, 16  // @event tile8_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+0, v_frag_b_3+0  // @event tile8_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+0, v_global_a_1, 0, 16  // @event tile8_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+0, v_frag_b_3+0  // @event tile8_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+24, v_global_a_2, 0, 16  // @event tile8_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

.macro step_9
    // Rotate TileK 9. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+12, v_global_b_0  // @event tile9_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+16, v_store_b_0, 0  // @event tile9_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event tile9_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event tile9_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event tile9_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile9_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+8, v_frag_b_0+0  // @event tile9_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+8, v_frag_b_0+0  // @event tile9_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+8, v_frag_b_0+0  // @event tile9_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 0, 1024  // @event tile9_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+8, v_frag_b_1+0  // @event tile9_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+8, v_frag_b_1+0  // @event tile9_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+8, v_frag_b_1+0  // @event tile9_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+8, v_frag_b_2+0  // @event tile9_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+8, v_frag_b_2+0  // @event tile9_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+8, v_frag_b_2+0  // @event tile9_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+8, v_frag_b_3+0  // @event tile9_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+8, v_global_a_0, 0, 16  // @event tile9_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+8, v_frag_b_3+0  // @event tile9_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+8, v_global_a_1, 0, 16  // @event tile9_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+8, v_frag_b_3+0  // @event tile9_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+0, v_global_a_2, 0, 16  // @event tile9_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

.macro step_10
    // Rotate TileK 10. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+16, v_global_b_0  // @event tile10_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+20, v_store_b_0, 2048  // @event tile10_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event tile10_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event tile10_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event tile10_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile10_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+16, v_frag_b_0+0  // @event tile10_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+16, v_frag_b_0+0  // @event tile10_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+16, v_frag_b_0+0  // @event tile10_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 2048, 3072  // @event tile10_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+16, v_frag_b_1+0  // @event tile10_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+16, v_frag_b_1+0  // @event tile10_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+16, v_frag_b_1+0  // @event tile10_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+16, v_frag_b_2+0  // @event tile10_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+16, v_frag_b_2+0  // @event tile10_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+16, v_frag_b_2+0  // @event tile10_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+16, v_frag_b_3+0  // @event tile10_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+16, v_global_a_0, 0, 16  // @event tile10_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+16, v_frag_b_3+0  // @event tile10_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+16, v_global_a_1, 0, 16  // @event tile10_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+16, v_frag_b_3+0  // @event tile10_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+8, v_global_a_2, 0, 16  // @event tile10_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

.macro step_11
    // Rotate TileK 11. VMcnt may retain 14 younger reads at entry.
    s_waitcnt lgkmcnt(0)
    addr_global_b 6
    load_global_b v_copy_b+20, v_global_b_0  // @event tile11_load_B_6_0
    s_waitcnt vmcnt(15)
    store_lds_b v_copy_b+0, v_store_b_0, 0  // @event tile11_write_B_1_0
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event tile11_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event tile11_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event tile11_read_B3_0_0
    s_waitcnt lgkmcnt(0)
    s_barrier  // @event tile11_pub1_1_0
    compute_k16 v_acc+0, v_frag_a_0+24, v_frag_b_0+0  // @event tile11_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+24, v_frag_b_0+0  // @event tile11_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+24, v_frag_b_0+0  // @event tile11_accG2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_0+0, v_read_b_0, v_read_b_1, 0, 1024  // @event tile11_read_B0_1_0
    compute_k16 v_acc+8, v_frag_a_0+24, v_frag_b_1+0  // @event tile11_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+24, v_frag_b_1+0  // @event tile11_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+24, v_frag_b_1+0  // @event tile11_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+24, v_frag_b_2+0  // @event tile11_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+24, v_frag_b_2+0  // @event tile11_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+24, v_frag_b_2+0  // @event tile11_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+24, v_frag_b_3+0  // @event tile11_accG9_0_0
    addr_global_a 4
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_0+24, v_global_a_0, 0, 16  // @event tile11_read_A0_4_0
    compute_k16 v_acc+56, v_frag_a_1+24, v_frag_b_3+0  // @event tile11_accG10_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_a v_frag_a_1+24, v_global_a_1, 0, 16  // @event tile11_read_A1_4_0
    compute_k16 v_acc+88, v_frag_a_2+24, v_frag_b_3+0  // @event tile11_accG11_0_0
    addr_global_a 3
    read_k16_a v_frag_a_2+16, v_global_a_2, 0, 16  // @event tile11_read_A2_3_0
    s_add_u32 s[s_pos], s[s_pos], 1
    s_cmp_eq_u32 s[s_pos], s[s_tiles]
    s_cselect_b32 s[s_pos], 0, s[s_pos]
    s_sub_u32 s[s_left], s[s_left], 1
.endm

// Advance while s_left > 1. Each exit selects the matching physical final slot.
.macro coreloop
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail0
.Lperiod:
    step_0
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail1
    step_1
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail2
    step_2
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail3
    step_3
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail4
    step_4
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail5
    step_5
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail6
    step_6
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail7
    step_7
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail8
    step_8
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail9
    step_9
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail10
    step_10
    s_cmp_eq_u32 s[s_left], 1
    s_cbranch_scc1 .Ltail11
    step_11
    s_cmp_gt_u32 s[s_left], 1
    s_cbranch_scc1 .Lperiod
.endm

.macro epilogue
.Ltail0:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event end0_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event end0_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event end0_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+0, v_frag_b_0+0  // @event end0_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+0, v_frag_b_0+0  // @event end0_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+0, v_frag_b_0+0  // @event end0_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+0, v_frag_b_1+0  // @event end0_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+0, v_frag_b_1+0  // @event end0_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+0, v_frag_b_1+0  // @event end0_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+0, v_frag_b_2+0  // @event end0_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+0, v_frag_b_2+0  // @event end0_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+0, v_frag_b_2+0  // @event end0_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+0, v_frag_b_3+0  // @event end0_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+0, v_frag_b_3+0  // @event end0_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+0, v_frag_b_3+0  // @event end0_accG11_0_0
    s_branch .Lconsume
.Ltail1:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event end1_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event end1_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event end1_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+8, v_frag_b_0+0  // @event end1_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+8, v_frag_b_0+0  // @event end1_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+8, v_frag_b_0+0  // @event end1_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+8, v_frag_b_1+0  // @event end1_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+8, v_frag_b_1+0  // @event end1_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+8, v_frag_b_1+0  // @event end1_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+8, v_frag_b_2+0  // @event end1_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+8, v_frag_b_2+0  // @event end1_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+8, v_frag_b_2+0  // @event end1_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+8, v_frag_b_3+0  // @event end1_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+8, v_frag_b_3+0  // @event end1_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+8, v_frag_b_3+0  // @event end1_accG11_0_0
    s_branch .Lconsume
.Ltail2:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event end2_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event end2_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event end2_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+16, v_frag_b_0+0  // @event end2_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+16, v_frag_b_0+0  // @event end2_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+16, v_frag_b_0+0  // @event end2_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+16, v_frag_b_1+0  // @event end2_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+16, v_frag_b_1+0  // @event end2_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+16, v_frag_b_1+0  // @event end2_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+16, v_frag_b_2+0  // @event end2_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+16, v_frag_b_2+0  // @event end2_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+16, v_frag_b_2+0  // @event end2_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+16, v_frag_b_3+0  // @event end2_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+16, v_frag_b_3+0  // @event end2_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+16, v_frag_b_3+0  // @event end2_accG11_0_0
    s_branch .Lconsume
.Ltail3:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event end3_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event end3_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event end3_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+24, v_frag_b_0+0  // @event end3_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+24, v_frag_b_0+0  // @event end3_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+24, v_frag_b_0+0  // @event end3_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+24, v_frag_b_1+0  // @event end3_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+24, v_frag_b_1+0  // @event end3_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+24, v_frag_b_1+0  // @event end3_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+24, v_frag_b_2+0  // @event end3_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+24, v_frag_b_2+0  // @event end3_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+24, v_frag_b_2+0  // @event end3_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+24, v_frag_b_3+0  // @event end3_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+24, v_frag_b_3+0  // @event end3_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+24, v_frag_b_3+0  // @event end3_accG11_0_0
    s_branch .Lconsume
.Ltail4:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event end4_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event end4_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event end4_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+0, v_frag_b_0+0  // @event end4_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+0, v_frag_b_0+0  // @event end4_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+0, v_frag_b_0+0  // @event end4_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+0, v_frag_b_1+0  // @event end4_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+0, v_frag_b_1+0  // @event end4_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+0, v_frag_b_1+0  // @event end4_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+0, v_frag_b_2+0  // @event end4_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+0, v_frag_b_2+0  // @event end4_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+0, v_frag_b_2+0  // @event end4_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+0, v_frag_b_3+0  // @event end4_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+0, v_frag_b_3+0  // @event end4_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+0, v_frag_b_3+0  // @event end4_accG11_0_0
    s_branch .Lconsume
.Ltail5:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event end5_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event end5_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event end5_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+8, v_frag_b_0+0  // @event end5_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+8, v_frag_b_0+0  // @event end5_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+8, v_frag_b_0+0  // @event end5_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+8, v_frag_b_1+0  // @event end5_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+8, v_frag_b_1+0  // @event end5_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+8, v_frag_b_1+0  // @event end5_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+8, v_frag_b_2+0  // @event end5_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+8, v_frag_b_2+0  // @event end5_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+8, v_frag_b_2+0  // @event end5_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+8, v_frag_b_3+0  // @event end5_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+8, v_frag_b_3+0  // @event end5_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+8, v_frag_b_3+0  // @event end5_accG11_0_0
    s_branch .Lconsume
.Ltail6:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event end6_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event end6_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event end6_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+16, v_frag_b_0+0  // @event end6_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+16, v_frag_b_0+0  // @event end6_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+16, v_frag_b_0+0  // @event end6_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+16, v_frag_b_1+0  // @event end6_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+16, v_frag_b_1+0  // @event end6_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+16, v_frag_b_1+0  // @event end6_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+16, v_frag_b_2+0  // @event end6_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+16, v_frag_b_2+0  // @event end6_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+16, v_frag_b_2+0  // @event end6_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+16, v_frag_b_3+0  // @event end6_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+16, v_frag_b_3+0  // @event end6_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+16, v_frag_b_3+0  // @event end6_accG11_0_0
    s_branch .Lconsume
.Ltail7:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event end7_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event end7_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event end7_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+24, v_frag_b_0+0  // @event end7_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+24, v_frag_b_0+0  // @event end7_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+24, v_frag_b_0+0  // @event end7_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+24, v_frag_b_1+0  // @event end7_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+24, v_frag_b_1+0  // @event end7_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+24, v_frag_b_1+0  // @event end7_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+24, v_frag_b_2+0  // @event end7_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+24, v_frag_b_2+0  // @event end7_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+24, v_frag_b_2+0  // @event end7_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+24, v_frag_b_3+0  // @event end7_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+24, v_frag_b_3+0  // @event end7_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+24, v_frag_b_3+0  // @event end7_accG11_0_0
    s_branch .Lconsume
.Ltail8:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event end8_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event end8_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event end8_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+0, v_frag_b_0+0  // @event end8_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+0, v_frag_b_0+0  // @event end8_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+0, v_frag_b_0+0  // @event end8_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+0, v_frag_b_1+0  // @event end8_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+0, v_frag_b_1+0  // @event end8_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+0, v_frag_b_1+0  // @event end8_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+0, v_frag_b_2+0  // @event end8_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+0, v_frag_b_2+0  // @event end8_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+0, v_frag_b_2+0  // @event end8_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+0, v_frag_b_3+0  // @event end8_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+0, v_frag_b_3+0  // @event end8_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+0, v_frag_b_3+0  // @event end8_accG11_0_0
    s_branch .Lconsume
.Ltail9:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event end9_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event end9_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event end9_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+8, v_frag_b_0+0  // @event end9_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+8, v_frag_b_0+0  // @event end9_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+8, v_frag_b_0+0  // @event end9_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+8, v_frag_b_1+0  // @event end9_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+8, v_frag_b_1+0  // @event end9_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+8, v_frag_b_1+0  // @event end9_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+8, v_frag_b_2+0  // @event end9_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+8, v_frag_b_2+0  // @event end9_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+8, v_frag_b_2+0  // @event end9_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+8, v_frag_b_3+0  // @event end9_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+8, v_frag_b_3+0  // @event end9_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+8, v_frag_b_3+0  // @event end9_accG11_0_0
    s_branch .Lconsume
.Ltail10:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 256, 1280  // @event end10_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 512, 1536  // @event end10_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 768, 1792  // @event end10_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+16, v_frag_b_0+0  // @event end10_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+16, v_frag_b_0+0  // @event end10_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+16, v_frag_b_0+0  // @event end10_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+16, v_frag_b_1+0  // @event end10_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+16, v_frag_b_1+0  // @event end10_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+16, v_frag_b_1+0  // @event end10_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+16, v_frag_b_2+0  // @event end10_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+16, v_frag_b_2+0  // @event end10_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+16, v_frag_b_2+0  // @event end10_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+16, v_frag_b_3+0  // @event end10_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+16, v_frag_b_3+0  // @event end10_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+16, v_frag_b_3+0  // @event end10_accG11_0_0
    s_branch .Lconsume
.Ltail11:
    read_k16_b v_frag_b_1+0, v_read_b_0, v_read_b_1, 2304, 3328  // @event end11_read_B1_0_0
    read_k16_b v_frag_b_2+0, v_read_b_0, v_read_b_1, 2560, 3584  // @event end11_read_B2_0_0
    s_waitcnt_depctr depctr_va_vdst(0)
    read_k16_b v_frag_b_3+0, v_read_b_0, v_read_b_1, 2816, 3840  // @event end11_read_B3_0_0
    s_waitcnt vmcnt(0)
    s_waitcnt lgkmcnt(0)
    compute_k16 v_acc+0, v_frag_a_0+24, v_frag_b_0+0  // @event end11_accG0_0_0
    compute_k16 v_acc+32, v_frag_a_1+24, v_frag_b_0+0  // @event end11_accG1_0_0
    compute_k16 v_acc+64, v_frag_a_2+24, v_frag_b_0+0  // @event end11_accG2_0_0
    compute_k16 v_acc+8, v_frag_a_0+24, v_frag_b_1+0  // @event end11_accG3_0_0
    compute_k16 v_acc+40, v_frag_a_1+24, v_frag_b_1+0  // @event end11_accG4_0_0
    compute_k16 v_acc+72, v_frag_a_2+24, v_frag_b_1+0  // @event end11_accG5_0_0
    compute_k16 v_acc+16, v_frag_a_0+24, v_frag_b_2+0  // @event end11_accG6_0_0
    compute_k16 v_acc+48, v_frag_a_1+24, v_frag_b_2+0  // @event end11_accG7_0_0
    compute_k16 v_acc+80, v_frag_a_2+24, v_frag_b_2+0  // @event end11_accG8_0_0
    compute_k16 v_acc+24, v_frag_a_0+24, v_frag_b_3+0  // @event end11_accG9_0_0
    compute_k16 v_acc+56, v_frag_a_1+24, v_frag_b_3+0  // @event end11_accG10_0_0
    compute_k16 v_acc+88, v_frag_a_2+24, v_frag_b_3+0  // @event end11_accG11_0_0
    s_branch .Lconsume
.Lconsume:
    // Release all fragment registers before reusing v0:7 as C addresses.
    s_waitcnt vmcnt(0) lgkmcnt(0)
    s_waitcnt_depctr depctr_va_vdst(0)
    // All waves must release the input rings before C reuses LDS.
    s_barrier
    addr_global_c
    store_c_tile
.endm

// ======================================================================
// 主函数
// ======================================================================
// Kernarg pointer and workgroup ID → indexed tile → C. Inline calls share registers.

.text
.globl gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c
.type gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c,@function
.p2align 8
gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c:
    s_setreg_imm32_b32 hwreg(26, 0, 2), 2
    load_kernargs
    s_waitcnt lgkmcnt(0)
    get_indices
    prologue
    coreloop
    epilogue
    s_endpgm
.Lend:
.size gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c, .Lend-gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c
.section .rodata,"a",@progbits
.p2align 6
.amdhsa_kernel gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c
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
