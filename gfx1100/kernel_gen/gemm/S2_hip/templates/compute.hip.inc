    // ---- Accumulate the outer product of the current K16 fragments ----------
    __device__ __forceinline__ void compute(const FragA& fa, const FragB& fb) {
#pragma unroll
        for (unsigned i = 0; i < kRepeatM; ++i)
#pragma unroll
            for (unsigned j = 0; j < kRepeatN; ++j)
                acc[i][j] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(
                    fa.data[i], fb.data[j], acc[i][j]);
    }
