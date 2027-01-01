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
        @events@
    }
};
}  // namespace

// ---- Kernel entry: all leading dimensions are in elements -----------------
extern "C" __global__ __launch_bounds__(kThreads)
