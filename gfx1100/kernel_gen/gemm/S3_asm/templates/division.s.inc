// ======================================================================
// 辅助函数
// ======================================================================

// s_karg points at the nine-argument ABI. Wait for LGKM before using the loaded SGPRs.
.macro load_kernargs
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

.macro get_indices
    // TG and thread ID → tile origins, wave coordinates and copy ownership.
    s_lshr_b32 s[s_cols], s[s_n], 5
    s_mul_i32 s[s_cols], s[s_cols], 0xaaaaaaab
    divmod_u32 s_block_row, s_block_col, s_tg, s_cols
    s_mul_i32 s[s_block_row], s[s_block_row], TILE_MN
    s_mul_i32 s[s_block_col], s[s_block_col], TILE_MN
