    // ---- Epilogue: publish scalar WMMA results, gather row packs -----------
    __device__ __forceinline__ float* addr_lds_c_store(unsigned slot, unsigned e) const {
        const unsigned row = 2 * e + lane_half;
        const unsigned col = physical_c_column(row, lane_row16);
        return &lds.output[wave_id][slot][row][col];
    }

    __device__ __forceinline__ const float* addr_lds_c_load(unsigned slot, unsigned u) const {
        const unsigned row = u / kVectorsPerRow;
        const unsigned col = physical_c_column(row, u % kVectorsPerRow * kVectorC);
        return &lds.output[wave_id][slot][row][col];
    }

    __device__ __forceinline__ void publish_c(unsigned slot, unsigned i, unsigned j) const {
        // The two halves of this wave supply the even and odd rows.
#pragma unroll
        for (unsigned e = 0; e < kWmmaM / 2; ++e)
            *addr_lds_c_store(slot, e) = acc[i][j][e];
    }

    __device__ __forceinline__ void store_c_vectors(
        float* C, unsigned ldc, unsigned slot, unsigned first_row, unsigned first_col) const {
        const unsigned lane = tid % kWaveSize;
#pragma unroll
        for (unsigned round = 0; round < kRounds; ++round) {
            const unsigned u = round * kWaveSize + lane;
            const unsigned row = first_row + u / kVectorsPerRow;
            const unsigned col = first_col + u % kVectorsPerRow * kVectorC;
            const float* src = addr_lds_c_load(slot, u);
            float* dst = addr_global_c(C, row, col, ldc);
            OutputPack values;
            constexpr unsigned alignment = alignof(OutputPack);
            __builtin_memcpy(&values, __builtin_assume_aligned(src, alignment), sizeof(values));
            __builtin_memcpy(__builtin_assume_aligned(dst, alignment), &values, sizeof(values));
        }
    }

    __device__ __forceinline__ void write_back(float* C, unsigned ldc) const {
        // Consecutive accumulator fragments share a pass, including across row boundaries.
        for (unsigned first = 0; first < kFragments; first += kFragmentsPerPass) {
            const unsigned remaining = kFragments - first;
            const unsigned count = remaining < kFragmentsPerPass ? remaining : kFragmentsPerPass;

            // Retire input-panel reads or the previous pass's gather before slot reuse.
            __syncthreads();
            for (unsigned slot = 0; slot < count; ++slot) {
                const unsigned fragment = first + slot;
                publish_c(slot, fragment / kRepeatN, fragment % kRepeatN);
            }

            // Every source lane must publish before another lane gathers.
            __syncthreads();
            for (unsigned slot = 0; slot < count; ++slot) {
                const unsigned fragment = first + slot;
                const unsigned i = fragment / kRepeatN;
                const unsigned j = fragment % kRepeatN;
                const unsigned row = block_row + wave_row + i * kWmmaM;
                const unsigned col = block_col + wave_col + j * kWmmaN;
                store_c_vectors(C, ldc, slot, row, col);
            }
        }
    }
};
}  // namespace

// ---- Kernel entry: all leading dimensions are in elements -----------------
extern "C" __global__ __launch_bounds__(kThreads)
