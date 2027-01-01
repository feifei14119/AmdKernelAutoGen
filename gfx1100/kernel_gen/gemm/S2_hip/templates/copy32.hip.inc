    __device__ __forceinline__ void prefetch_a(CopyA& dst, unsigned q) {
        const unsigned k_col = physical_k(q) + copy_pack * kPackK;
#pragma unroll
        for (unsigned i = 0; i < kCopyItersA; ++i)
            dst.data[i] = load_pack16(addr_global_a(A, block_row + copy_base + i * kRowsPerGroup, k_col, lda));
    }

    __device__ __forceinline__ void prefetch_b(CopyB& dst, unsigned q) {
        const unsigned k_row = physical_k(q) + copy_pack * kPackK;
#pragma unroll
        for (unsigned i = 0; i < kCopyItersB; ++i)
            dst.data[i] = load_pack16(addr_global_b(B, block_col + copy_base + i * kRowsPerGroup, k_row, ldb));
    }
