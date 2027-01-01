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
