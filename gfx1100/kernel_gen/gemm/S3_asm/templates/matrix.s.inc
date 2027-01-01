        .endr
    .endr
.endm

.macro store_c_tile
    addr_global_c
    .irp i,0,1,2
        .irp e,0,1,2,3,4,5,6,7
            s_waitcnt_depctr depctr_va_vdst(0)
            .irp j,0,1,2
                addr_global_c_tile_disp .Lc_disp\@, \j
                store_global_c v_acc+8*(3*\i+\j)+\e, .Lc_disp\@
            .endr
            .if 8*\i+\e < 23
                s_waitcnt_vscnt null, 0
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
