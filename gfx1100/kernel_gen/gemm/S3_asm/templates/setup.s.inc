// ======================================================================

// s_pos tracks (start + min(q + distance, T - 1)) % T after the add.
// s_byte_k holds the selected increment until both pointers use the new position.
.macro advance_pos distance
    s_cmp_gt_u32 s[s_left], \distance
    s_cselect_b32 s[s_byte_k], 1, 0
    s_add_u32 s[s_pos], s[s_pos], s[s_byte_k]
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

    s_waitcnt_depctr depctr_va_vdst(0)
    s_mov_b32 s[s_left], s[s_tiles]
