
__device__ __forceinline__ const _Float16* addr_global_a(
    const _Float16* a, unsigned row, unsigned k_col, unsigned lda) {
    return a + size_t(row) * lda + k_col;
}

__device__ __forceinline__ const _Float16* addr_global_b(
    const _Float16* b, unsigned col, unsigned k_row, unsigned ldb) {
    return b + size_t(col) * ldb + k_row;
}
