    // ---- Epilogue: each lane owns alternating rows of one WMMA column ------
    __device__ __forceinline__ void write_back(float* C, unsigned ldc) const {
#pragma unroll
        for (unsigned i = 0; i < kRepeatM; ++i)
#pragma unroll
            for (unsigned j = 0; j < kRepeatN; ++j) {
                const unsigned col = block_col + wave_col + j * kWmmaN + lane_row16;
#pragma unroll
                for (unsigned e = 0; e < 8; ++e) {
                    const unsigned row = block_row + wave_row + i * kWmmaM + 2 * e + lane_half;
                    *addr_global_c(C, row, col, ldc) = acc[i][j][e];
                }
            }
    }
};
}  // namespace

// ---- Kernel entry: all leading dimensions are in elements -----------------
extern "C" __global__ __launch_bounds__(kThreads)
