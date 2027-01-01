// FP16 RCR -> FP32, frozen product s_63ce55ad9f76f02c
// Logical tiles select ring slots. Only global addresses use staggered K.
#define TileM 192
#define TileN 64
#define TileK 16
#define WaveM 4
#define WaveN 1
#define WaveCnt (WaveM * WaveN)
#define BuffCnt 2

#include <hip/hip_runtime.h>

namespace {
// ---- Wave32 geometry and register vectors ---------------------------------
using Half8 = _Float16 __attribute__((ext_vector_type(8)));
using Half16 = _Float16 __attribute__((ext_vector_type(16)));
using Float8 = float __attribute__((ext_vector_type(8)));

constexpr unsigned kWaveTileM = TileM / WaveM;
constexpr unsigned kWaveTileN = TileN / WaveN;
constexpr unsigned kWmmaM = 16;
constexpr unsigned kWmmaN = 16;
constexpr unsigned kWmmaK = 16;
constexpr unsigned kRepeatM = kWaveTileM / kWmmaM;
constexpr unsigned kRepeatN = kWaveTileN / kWmmaN;
constexpr unsigned kPackK = 8;
constexpr unsigned kPacks = TileK / kPackK;
constexpr unsigned kThreads = 32 * WaveCnt;
constexpr unsigned kSteps = TileK / kWmmaK;
constexpr unsigned kPacksPerSubK = kWmmaK / kPackK;
constexpr unsigned kStagger = 0;
constexpr unsigned kTilesPerRound = 1;

constexpr unsigned kLdsSlotsB = BuffCnt;
constexpr unsigned kCopySlotsB = 6;
constexpr unsigned kCopyItersB = (TileN * kPacks + kThreads - 1) / kThreads;
constexpr unsigned kBaseB = 0;  // Half8 units

// ---- Shared storage: compact FP32 fragments in wave-private slots -------
using OutputPack = float __attribute__((ext_vector_type(4)));
static_assert(sizeof(OutputPack) == 16 && alignof(OutputPack) == 16);
constexpr unsigned kFragments = kRepeatM * kRepeatN;
constexpr unsigned kFragmentsPerPass = 2;
constexpr unsigned kLdsRowC = 64 / sizeof(float);
constexpr unsigned kVectorC = sizeof(OutputPack) / sizeof(float);
constexpr unsigned kVectorsPerRow = kWmmaN / kVectorC;
constexpr unsigned kWaveSize = kThreads / WaveCnt;
constexpr unsigned kRounds = kWmmaM * kVectorsPerRow / kWaveSize;
static_assert(kVectorsPerRow * kVectorC == kWmmaN);
static_assert(kLdsRowC >= kWmmaN && kLdsRowC % kVectorC == 0);
static_assert(kFragmentsPerPass * kWmmaM * kLdsRowC * sizeof(float) == 2048);
static_assert((kFragments + kFragmentsPerPass - 1) / kFragmentsPerPass == 6);
static_assert(kRounds * kWaveSize == kWmmaM * kVectorsPerRow);

union alignas(16) SharedStorage {
    Half8 inputs[kLdsSlotsB * kPacks * TileN];
    float output[WaveCnt][kFragmentsPerPass][kWmmaM][kLdsRowC];
};
__shared__ SharedStorage lds;
static_assert(sizeof(lds.output) == 8192, "LDS output region mismatch");
static_assert(sizeof(lds) == 8192, "LDS capacity mismatch");

// Both sides use this mapping. Padding columns never belong to a global store.
__device__ __forceinline__ unsigned physical_c_column(unsigned row, unsigned col) {
    return col;
}


__device__ __forceinline__ unsigned lds_swizzle_row(unsigned row, unsigned pack) {
    return row ^ ((pack * 4u) & 7u);
}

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
    Half16 fragA0[4];
    Half16 fragA1[4];
    Half16 fragA2[4];
    Half16 fragB0[1];
    Half16 fragB1[1];
    Half16 fragB2[1];
    Half16 fragB3[1];
    Half8 copyB[kCopySlotsB][kCopyItersB];

    // ---- A: global -> WMMA --------------------------------------------

    __device__ __forceinline__ const _Float16* addr_global_a(unsigned t, unsigned row, unsigned pack) const {
        return A + (block_row + row) * lda + physical_k(t) + pack * kPackK;
    }

    __device__ __forceinline__ Half16 read_k16_a(unsigned t, unsigned sub, unsigned index) const {
        const unsigned row = wave_row + index * kWmmaM + lane_row16;
        const unsigned pack = sub * kPacksPerSubK;
        Half8 pair[] = {load_pack16(addr_global_a(t, row, pack)),
                        load_pack16(addr_global_a(t, row, pack + 1))};
        return __builtin_bit_cast(Half16, pair);
    }

    __device__ __forceinline__ void fill_a0(unsigned t, unsigned sub) {
        const unsigned step = t * kSteps + sub;
        fragA0[step % 4] = read_k16_a(t, sub, 0);
    }

    __device__ __forceinline__ void fill_a1(unsigned t, unsigned sub) {
        const unsigned step = t * kSteps + sub;
        fragA1[step % 4] = read_k16_a(t, sub, 1);
    }

    __device__ __forceinline__ void fill_a2(unsigned t, unsigned sub) {
        const unsigned step = t * kSteps + sub;
        fragA2[step % 4] = read_k16_a(t, sub, 2);
    }

    // ---- B: global -> LDS -> WMMA --------------------------------------------

    __device__ __forceinline__ const _Float16* addr_global_b(unsigned t, unsigned row, unsigned pack) const {
        row = (row & ~15u) + ((row & 15u) >> 1) + 8 * (row & 1u);
        return B + (block_col + row) * ldb + physical_k(t) + pack * kPackK;
    }

    __device__ __forceinline__ Half8* addr_lds_b_store(unsigned t, unsigned row, unsigned pack) const {
        const unsigned slot = t % kLdsSlotsB;
        const unsigned panel = kBaseB + slot * kPacks * TileN;
        return &lds.inputs[panel + pack * TileN + lds_swizzle_row(row, pack)];
    }

    __device__ __forceinline__ const Half8* addr_lds_b_load(unsigned t, unsigned row, unsigned pack) const {
        const unsigned slot = t % kLdsSlotsB;
        const unsigned panel = kBaseB + slot * kPacks * TileN;
        return &lds.inputs[panel + pack * TileN + lds_swizzle_row(row, pack)];
    }

    __device__ __forceinline__ void prefetch_b(unsigned t) {
#pragma unroll
        for (unsigned i = 0; i < kCopyItersB; ++i) {
            const unsigned index = tid + i * kThreads;
            const unsigned row = index / kPacks;
            const unsigned pack = index % kPacks;
            if (row < TileN) copyB[t % kCopySlotsB][i] = load_pack16(addr_global_b(t, row, pack));
        }
    }

    __device__ __forceinline__ void publish_b(unsigned t) {
#pragma unroll
        for (unsigned i = 0; i < kCopyItersB; ++i) {
            const unsigned index = tid + i * kThreads;
            const unsigned row = index / kPacks;
            const unsigned pack = index % kPacks;
            if (row < TileN) *addr_lds_b_store(t, row, pack) = copyB[t % kCopySlotsB][i];
        }
    }

    __device__ __forceinline__ Half16 read_k16_b(unsigned t, unsigned sub, unsigned index) const {
        const unsigned row = wave_col + index * kWmmaN + lane_row16;
        const unsigned pack = sub * kPacksPerSubK;
        Half8 pair[] = {*addr_lds_b_load(t, row, pack),
                        *addr_lds_b_load(t, row, pack + 1)};
        return __builtin_bit_cast(Half16, pair);
    }

    __device__ __forceinline__ void fill_b0(unsigned t, unsigned sub) {
        const unsigned step = t * kSteps + sub;
        fragB0[step % 1] = read_k16_b(t, sub, 0);
    }

    __device__ __forceinline__ void fill_b1(unsigned t, unsigned sub) {
        const unsigned step = t * kSteps + sub;
        fragB1[step % 1] = read_k16_b(t, sub, 1);
    }

    __device__ __forceinline__ void fill_b2(unsigned t, unsigned sub) {
        const unsigned step = t * kSteps + sub;
        fragB2[step % 1] = read_k16_b(t, sub, 2);
    }

    __device__ __forceinline__ void fill_b3(unsigned t, unsigned sub) {
        const unsigned step = t * kSteps + sub;
        fragB3[step % 1] = read_k16_b(t, sub, 3);
    }

    // ---- WMMA groups in frozen accumulator order ---------------------------

    __device__ __forceinline__ void compute_0(unsigned step) {
        acc[0][0] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB0[step % 1], fragA0[step % 4], acc[0][0]);
    }

    __device__ __forceinline__ void compute_1(unsigned step) {
        acc[1][0] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB0[step % 1], fragA1[step % 4], acc[1][0]);
    }

    __device__ __forceinline__ void compute_2(unsigned step) {
        acc[2][0] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB0[step % 1], fragA2[step % 4], acc[2][0]);
    }

    __device__ __forceinline__ void compute_3(unsigned step) {
        acc[0][1] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB1[step % 1], fragA0[step % 4], acc[0][1]);
    }

    __device__ __forceinline__ void compute_4(unsigned step) {
        acc[1][1] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB1[step % 1], fragA1[step % 4], acc[1][1]);
    }

    __device__ __forceinline__ void compute_5(unsigned step) {
        acc[2][1] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB1[step % 1], fragA2[step % 4], acc[2][1]);
    }

    __device__ __forceinline__ void compute_6(unsigned step) {
        acc[0][2] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB2[step % 1], fragA0[step % 4], acc[0][2]);
    }

    __device__ __forceinline__ void compute_7(unsigned step) {
        acc[1][2] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB2[step % 1], fragA1[step % 4], acc[1][2]);
    }

    __device__ __forceinline__ void compute_8(unsigned step) {
        acc[2][2] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB2[step % 1], fragA2[step % 4], acc[2][2]);
    }

    __device__ __forceinline__ void compute_9(unsigned step) {
        acc[0][3] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB3[step % 1], fragA0[step % 4], acc[0][3]);
    }

    __device__ __forceinline__ void compute_10(unsigned step) {
        acc[1][3] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB3[step % 1], fragA1[step % 4], acc[1][3]);
    }

    __device__ __forceinline__ void compute_11(unsigned step) {
        acc[2][3] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
            fragB3[step % 1], fragA2[step % 4], acc[2][3]);
    }

    // ---- Prologue: fill initial slots before entering the repeated schedule --

    __device__ __forceinline__ void prologue() {
        if (0 < tiles) prefetch_b(0);  // load_B
        if (1 < tiles) prefetch_b(1);  // load_B
        if (2 < tiles) prefetch_b(2);  // load_B
        if (0 < tiles) fill_a0(0, 0);  // read_A0
        if (0 < tiles) fill_a1(0, 0);  // read_A1
        if (3 < tiles) prefetch_b(3);  // load_B
        if (1 < tiles) fill_a0(1, 0);  // read_A0
        if (1 < tiles) fill_a1(1, 0);  // read_A1
        if (0 < tiles) fill_a2(0, 0);  // read_A2
        if (4 < tiles) prefetch_b(4);  // load_B
        if (2 < tiles) fill_a0(2, 0);  // read_A0
        if (2 < tiles) fill_a1(2, 0);  // read_A1
        if (1 < tiles) fill_a2(1, 0);  // read_A2
        if (5 < tiles) prefetch_b(5);  // load_B
        if (0 < tiles) publish_b(0);  // write_B
        if (0 < tiles) __syncthreads();  // pub1
        if (0 < tiles) fill_b0(0, 0);  // read_B0
        if (3 < tiles) fill_a0(3, 0);  // read_A0
        if (3 < tiles) fill_a1(3, 0);  // read_A1
        if (2 < tiles) fill_a2(2, 0);  // read_A2
    }

    // ---- Main pipeline: guard each future tile to drain without padding ----
    // Barriers protect LDS publication and slot reuse across waves.

    __device__ __forceinline__ void coreloop(unsigned q) {
        if (q + 6 < tiles) prefetch_b(q + 6);  // load_B
        if (q + 1 < tiles) publish_b(q + 1);  // write_B
        if (q < tiles) fill_b1(q, 0);  // read_B1
        if (q < tiles) fill_b2(q, 0);  // read_B2
        if (q < tiles) fill_b3(q, 0);  // read_B3
        if (q + 1 < tiles) __syncthreads();  // pub1
        if (q < tiles) compute_0((q) * kSteps + 0);  // accG0
        if (q < tiles) compute_1((q) * kSteps + 0);  // accG1
        if (q < tiles) compute_2((q) * kSteps + 0);  // accG2
        if (q + 1 < tiles) fill_b0(q + 1, 0);  // read_B0
        if (q < tiles) compute_3((q) * kSteps + 0);  // accG3
        if (q < tiles) compute_4((q) * kSteps + 0);  // accG4
        if (q < tiles) compute_5((q) * kSteps + 0);  // accG5
        if (q < tiles) compute_6((q) * kSteps + 0);  // accG6
        if (q < tiles) compute_7((q) * kSteps + 0);  // accG7
        if (q < tiles) compute_8((q) * kSteps + 0);  // accG8
        if (q < tiles) compute_9((q) * kSteps + 0);  // accG9
        if (q + 4 < tiles) fill_a0(q + 4, 0);  // read_A0
        if (q < tiles) compute_10((q) * kSteps + 0);  // accG10
        if (q + 4 < tiles) fill_a1(q + 4, 0);  // read_A1
        if (q < tiles) compute_11((q) * kSteps + 0);  // accG11
        if (q + 3 < tiles) fill_a2(q + 3, 0);  // read_A2
    }

    // ---- Epilogue: N16 placement yields two contiguous FP32x4 packs ---------
    __device__ __forceinline__ const float* addr_lds_c_load(unsigned slot, unsigned u) const {
        return &lds.output[wave_id][slot][u / kVectorsPerRow][u % kVectorsPerRow * kVectorC];
    }

    __device__ __forceinline__ void publish_c(unsigned slot, unsigned i, unsigned j) const {
        static_assert(kVectorC == 4 && kWmmaN == 16);
        // Transposed WMMA gives this lane physical indices 2*e + lane_half.
        // The B permutation makes them logical columns 8*lane_half + e.
        const float* source = reinterpret_cast<const float*>(&acc[i][j]);
#pragma unroll
        for (unsigned e = 0; e < 8; e += kVectorC) {
            float* dest = &lds.output[wave_id][slot][lane_row16][8 * lane_half + e];
            __builtin_memcpy(__builtin_assume_aligned(dest, 16), source + e, sizeof(OutputPack));
        }
    }
    __device__ __forceinline__ void reload_c(unsigned slot, OutputPack* packs) const {
#pragma unroll
        for (unsigned r = 0; r < kRounds; ++r) {
            const float* src = addr_lds_c_load(slot, r * kWaveSize + tid % kWaveSize);
            __builtin_memcpy(packs + r, __builtin_assume_aligned(src, 16), sizeof(OutputPack));
        }
    }

    __device__ __forceinline__ void commit_c(float* C, unsigned ldc, unsigned i, unsigned j,
                                             const OutputPack* packs) const {
#pragma unroll
        for (unsigned r = 0; r < kRounds; ++r) {
            unsigned u = r * kWaveSize + tid % kWaveSize;
            unsigned row = block_row + wave_row + i * kWmmaM + u / kVectorsPerRow;
            unsigned col = block_col + wave_col + j * kWmmaN + u % kVectorsPerRow * kVectorC;
            float* dst = addr_global_c(C, row, col, ldc);
            __builtin_memcpy(__builtin_assume_aligned(dst, 16), packs + r, sizeof(OutputPack));
        }
    }

    __device__ __forceinline__ void write_back(float* C, unsigned ldc) const {
        OutputPack packs[kFragments][kRounds];
        __syncthreads();
        publish_c(0, 0 / kRepeatN, 0 % kRepeatN);
        __builtin_amdgcn_wave_barrier();
        publish_c(1, 1 / kRepeatN, 1 % kRepeatN);
        reload_c(0, packs[0]);
        __builtin_amdgcn_wave_barrier();
        publish_c(0, 2 / kRepeatN, 2 % kRepeatN);
        reload_c(1, packs[1]);
        commit_c(C, ldc, 0 / kRepeatN, 0 % kRepeatN, packs[0]);
        __builtin_amdgcn_wave_barrier();
        publish_c(1, 3 / kRepeatN, 3 % kRepeatN);
        reload_c(0, packs[2]);
        commit_c(C, ldc, 1 / kRepeatN, 1 % kRepeatN, packs[1]);
        __builtin_amdgcn_wave_barrier();
        publish_c(0, 4 / kRepeatN, 4 % kRepeatN);
        reload_c(1, packs[3]);
        commit_c(C, ldc, 2 / kRepeatN, 2 % kRepeatN, packs[2]);
        __builtin_amdgcn_wave_barrier();
        publish_c(1, 5 / kRepeatN, 5 % kRepeatN);
        reload_c(0, packs[4]);
        commit_c(C, ldc, 3 / kRepeatN, 3 % kRepeatN, packs[3]);
        __builtin_amdgcn_wave_barrier();
        publish_c(0, 6 / kRepeatN, 6 % kRepeatN);
        reload_c(1, packs[5]);
        commit_c(C, ldc, 4 / kRepeatN, 4 % kRepeatN, packs[4]);
        __builtin_amdgcn_wave_barrier();
        publish_c(1, 7 / kRepeatN, 7 % kRepeatN);
        reload_c(0, packs[6]);
        commit_c(C, ldc, 5 / kRepeatN, 5 % kRepeatN, packs[5]);
        __builtin_amdgcn_wave_barrier();
        publish_c(0, 8 / kRepeatN, 8 % kRepeatN);
        reload_c(1, packs[7]);
        commit_c(C, ldc, 6 / kRepeatN, 6 % kRepeatN, packs[6]);
        __builtin_amdgcn_wave_barrier();
        publish_c(1, 9 / kRepeatN, 9 % kRepeatN);
        reload_c(0, packs[8]);
        commit_c(C, ldc, 7 / kRepeatN, 7 % kRepeatN, packs[7]);
        __builtin_amdgcn_wave_barrier();
        publish_c(0, 10 / kRepeatN, 10 % kRepeatN);
        reload_c(1, packs[9]);
        commit_c(C, ldc, 8 / kRepeatN, 8 % kRepeatN, packs[8]);
        __builtin_amdgcn_wave_barrier();
        publish_c(1, 11 / kRepeatN, 11 % kRepeatN);
        reload_c(0, packs[10]);
        commit_c(C, ldc, 9 / kRepeatN, 9 % kRepeatN, packs[9]);
        __builtin_amdgcn_wave_barrier();
        reload_c(1, packs[11]);
        commit_c(C, ldc, 10 / kRepeatN, 10 % kRepeatN, packs[10]);
        __builtin_amdgcn_wave_barrier();
        commit_c(C, ldc, 11 / kRepeatN, 11 % kRepeatN, packs[11]);
    }
};
}  // namespace

// ---- Kernel entry: all leading dimensions are in elements -----------------
extern "C" __global__ __launch_bounds__(kThreads)
void gemm_fp16_1tg_4wv_48Mx4_64Nx1_16K_2buff_auto_63ce55ad9f76f02c(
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
    // The output pack must be aligned at the beginning of every output row.
    if ((reinterpret_cast<uintptr_t>(C) % alignof(OutputPack)) != 0 || ldc % kVectorC != 0)
        return;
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
    state.prologue();
    for (unsigned q = 0; q < tiles; q += kTilesPerRound)
        state.coreloop(q);
    state.write_back(C, ldc);
}
