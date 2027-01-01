struct Panel {
    Half8 a[kPacks][TileM];
    Half8 b[kPacks][TileN];
};
__shared__ Panel lds[BuffCnt];

struct CopyA { Half8 data[kCopyItersA]; };
struct CopyB { Half8 data[kCopyItersB]; };
struct FragA { Half16 data[kRepeatM]; };
struct FragB { Half16 data[kRepeatN]; };

__device__ __forceinline__ unsigned lds_swizzle_row(unsigned r, unsigned q) {
    return r ^ ((2 * q) % kSwizzleMod);
}

__device__ __forceinline__ Half8* addr_lds_a_store(Panel& panel, unsigned pack, unsigned row) {
    return &panel.a[pack][lds_swizzle_row(row, pack)];
}

__device__ __forceinline__ Half8* addr_lds_b_store(Panel& panel, unsigned pack, unsigned col) {
    return &panel.b[pack][lds_swizzle_row(col, pack)];
}

__device__ __forceinline__ const Half8* addr_lds_a_load(
    const Panel& panel, unsigned pack, unsigned row) {
    return &panel.a[pack][lds_swizzle_row(row, pack)];
}

__device__ __forceinline__ const Half8* addr_lds_b_load(
    const Panel& panel, unsigned pack, unsigned col) {
    return &panel.b[pack][lds_swizzle_row(col, pack)];
}

__device__ __forceinline__ Half16 load_frag_a(const Panel& panel, unsigned row, unsigned sub_k) {
    const unsigned q0 = sub_k * kPacksPerSubK;
    Half8 pair[2] = {*addr_lds_a_load(panel, q0, row), *addr_lds_a_load(panel, q0 + 1, row)};
    return __builtin_bit_cast(Half16, pair);
}

__device__ __forceinline__ Half16 load_frag_b(const Panel& panel, unsigned col, unsigned sub_k) {
    const unsigned q0 = sub_k * kPacksPerSubK;
    Half8 pair[2] = {*addr_lds_b_load(panel, q0, col), *addr_lds_b_load(panel, q0 + 1, col)};
    return __builtin_bit_cast(Half16, pair);
}
