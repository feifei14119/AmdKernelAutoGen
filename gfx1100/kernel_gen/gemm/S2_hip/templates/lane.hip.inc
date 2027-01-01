
// ---- Lane coordinates and per-thread storage ------------------------------
struct Lane {
    const _Float16* A;
    const _Float16* B;
    unsigned M, N, lda, ldb;
    unsigned tid, wave_id, lane_row16, lane_half;
    unsigned block_row, block_col, wave_row, wave_col;
    unsigned tiles, start_tile;

    // Ring slots advance in logical order. Rotate only the global K origin.
    __device__ __forceinline__ unsigned physical_k(unsigned t) const {
        return ((start_tile + t) % tiles) * TileK;
    }

    Float8 acc[kRepeatM][kRepeatN] = {};
