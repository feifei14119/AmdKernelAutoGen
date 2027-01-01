// ---- Vector loads and output addresses in elements ------------------------
__device__ __forceinline__ Half8 load_pack16(const _Float16* p) {
    Half8 v;
    __builtin_memcpy(&v, __builtin_assume_aligned(p, 16), sizeof(v));
    return v;
}

__device__ __forceinline__ float* addr_global_c(
    float* c, unsigned row, unsigned col, unsigned ldc) {
    return c + size_t(row) * ldc + col;
}
