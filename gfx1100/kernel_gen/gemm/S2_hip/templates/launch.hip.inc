    const _Float16* __restrict__ A,
    const _Float16* __restrict__ B,
    float* __restrict__ C,
    unsigned M,
    unsigned N,
    unsigned K,
    unsigned lda,
    unsigned ldb,
    unsigned ldc) {
    // ---- Validate full tiles and map the workgroup and lane ----------------
    const unsigned tid = threadIdx.x;
    const unsigned tg_id = blockIdx.x;
    if (blockDim.x != kThreads || M == 0 || N == 0 || K == 0 ||
        (M % TileM) != 0 || (N % TileN) != 0 || (K % TileK) != 0 ||
        lda < K || ldb < K || ldc < N || (lda % kPackK) != 0 || (ldb % kPackK) != 0) {
        return;
    }
    const unsigned grid_m = M / TileM;
    const unsigned grid_n = N / TileN;
    if (gridDim.x != grid_m * grid_n) return;

    const unsigned block_row = (tg_id / grid_n) * TileM;
    const unsigned block_col = (tg_id % grid_n) * TileN;

    // The two 16-lane halves write even and odd rows of the same columns.
    const unsigned wave_id = tid / 32;
    const unsigned lane = tid % 32;
    const unsigned wave_row = (wave_id / WaveN) * kWaveTileM;
    const unsigned wave_col = (wave_id % WaveN) * kWaveTileN;
    const unsigned lane_row16 = lane % kWmmaM;
    const unsigned lane_half = lane / kWmmaM;

    const unsigned tiles = K / TileK;
    const unsigned start_tile = (tg_id * kStagger) % tiles;
    Lane state{A, B, M, N, lda, ldb, tid, wave_id, lane_row16, lane_half,
               block_row, block_col, wave_row, wave_col, tiles, start_tile};
