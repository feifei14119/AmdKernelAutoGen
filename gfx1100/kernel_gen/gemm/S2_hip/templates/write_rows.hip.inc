    // ---- Epilogue: independent row addresses, adjacent columns per half wave ----
    __device__ __forceinline__ void write_back(float* C, unsigned ldc) const {
        // Process each exchanged M pair together. Each output keeps its original owner.
        constexpr unsigned kFragmentGroup = @fragment_group@;
        static_assert(kRepeatM % kFragmentGroup == 0, "incomplete row group");
#pragma unroll
        for (unsigned first = 0; first < kRepeatM; first += kFragmentGroup)
#pragma unroll
            for (unsigned e = 0; e < 8; ++e)
#pragma unroll
                for (unsigned member = 0; member < kFragmentGroup; ++member) {
                    const unsigned i = first + member;
                    const unsigned row = block_row + wave_row + i * kWmmaM + 2 * e + lane_half;
#pragma unroll
                    for (unsigned j = 0; j < kRepeatN; ++j) {
                        const unsigned col = block_col + wave_col + j * kWmmaN + lane_row16;
                        *addr_global_c(C, row, col, ldc) = acc[i][j][e];
                    }
                }
    }
};
}  // namespace

// ---- Kernel entry: all leading dimensions are in elements -----------------
extern "C" __global__ __launch_bounds__(kThreads)
