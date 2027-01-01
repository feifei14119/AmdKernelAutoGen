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
