    // ---- Epilogue: publish scalar WMMA results, gather row packs -----------
    __device__ __forceinline__ float* addr_lds_c_store(unsigned e) const {
        const unsigned row = 2 * e + lane_half;
        return &lds.output[wave_id][row][lane_row16];
    }

    __device__ __forceinline__ const float* addr_lds_c_load(unsigned u) const {
        const unsigned row = u / kVectorsPerRow;
        const unsigned col = u % kVectorsPerRow * kVectorC;
        return &lds.output[wave_id][row][col];
    }

    __device__ __forceinline__ void publish_c(unsigned i, unsigned j) const {
        // The two halves of this wave supply the even and odd rows.
#pragma unroll
        for (unsigned e = 0; e < kWmmaM / 2; ++e)
            *addr_lds_c_store(e) = acc[i][j][e];
    }

    __device__ __forceinline__ void store_c_vectors(
        float* C, unsigned ldc, unsigned first_row, unsigned first_col) const {
        const unsigned lane = tid % kWaveSize;
#pragma unroll
        for (unsigned round = 0; round < kRounds; ++round) {
            const unsigned u = round * kWaveSize + lane;
            const unsigned row = first_row + u / kVectorsPerRow;
            const unsigned col = first_col + u % kVectorsPerRow * kVectorC;
            const float* src = addr_lds_c_load(u);
            float* dst = addr_global_c(C, row, col, ldc);
            OutputPack values;
            constexpr unsigned alignment = alignof(OutputPack);
            __builtin_memcpy(&values, __builtin_assume_aligned(src, alignment), sizeof(values));
            __builtin_memcpy(__builtin_assume_aligned(dst, alignment), &values, sizeof(values));
        }
    }

    __device__ __forceinline__ void write_back(float* C, unsigned ldc) const {
        for (unsigned i = 0; i < kRepeatM; ++i) {
            const unsigned row = block_row + wave_row + i * kWmmaM;
            for (unsigned j = 0; j < kRepeatN; ++j) {
                const unsigned col = block_col + wave_col + j * kWmmaN;
                // Retire input-panel reads or the previous output gather before reuse.
                __syncthreads();
                publish_c(i, j);
                // Every source lane must publish before another lane gathers.
                __syncthreads();
                store_c_vectors(C, ldc, row, col);
            }
        }
    }
};
}  // namespace

// ---- Kernel entry: all leading dimensions are in elements -----------------
extern "C" __global__ __launch_bounds__(kThreads)
