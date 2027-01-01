// Frozen Design product s_d449de23b89786b7
#define TileM 64
#define TileN 192
#define TileK 32
#define WaveM 1
#define WaveN 4
#define BuffCnt 2
#include <hip/hip_runtime.h>

namespace {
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

constexpr unsigned kThreads=128;
__device__ __forceinline__ float* addr_global_c(float* p,unsigned row,unsigned col,unsigned stride) {
    return p+row*stride+col;
}
}
extern "C" __global__ __launch_bounds__(kThreads)
void gemm_fp16_1tg_4wv_64Mx1_48Nx4_32K_2buff_auto_d449de23b89786b7(
    const _Float16* __restrict__ A,
    const _Float16* __restrict__ B,
    float* __restrict__ C,
    unsigned M,
    unsigned N,
    unsigned K,
    unsigned lda,
    unsigned ldb,
    unsigned ldc) {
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

    const unsigned block_row = (tg_id % grid_m) * TileM;
    const unsigned block_col = (tg_id / grid_m) * TileN;

    const unsigned wave_id = tid / 32;
    const unsigned lane = tid % 32;
    const unsigned wave_row = (wave_id / WaveN) * kWaveTileM;
    const unsigned wave_col = (wave_id % WaveN) * kWaveTileN;
    const unsigned lane_row16 = lane % kWmmaM;
    const unsigned lane_half = lane / kWmmaM;

    const unsigned copy_pack = tid % kPacks;
    const unsigned copy_base = tid / kPacks;

    const unsigned tiles = K / TileK;

    const unsigned origin = (tg_id * 0u) % tiles;
    auto start = [&](unsigned q) { return ((origin+q)%tiles)*TileK; };
    auto load = [](const _Float16* p) { return *reinterpret_cast<const Half8*>(p); };
    auto swizzle = [](unsigned row,unsigned pack) {return row ^ ((pack*2u)&7u);};
    Float8 acc[kRepeatM][kRepeatN] = {};

    __shared__ Half8 shared[512];
    Half16 poolA[3];
    Half8 copyA[2][2];
    Half16 fB0[4];
    Half16 fB1[4];
    Half16 fB2[4];
    // load_A q+0 sub=0
    if (0u+0u < tiles) {
        const unsigned t = 0u+0u;
        const unsigned slot=0+(t%2)*256;
        #pragma unroll
        for(unsigned i=0;i<2;++i) {
            unsigned idx=tid+i*kThreads, row=idx/kPacks, pack=idx%kPacks;
            if (row<64) copyA[t%2][i]=load(A+(block_row+row)*lda+start(t)+8*pack);
        }
    }
    // load_A q+1 sub=0
    if (0u+1u < tiles) {
        const unsigned t = 0u+1u;
        const unsigned slot=0+(t%2)*256;
        #pragma unroll
        for(unsigned i=0;i<2;++i) {
            unsigned idx=tid+i*kThreads, row=idx/kPacks, pack=idx%kPacks;
            if (row<64) copyA[t%2][i]=load(A+(block_row+row)*lda+start(t)+8*pack);
        }
    }
    // read_B0 q+0 sub=0
    if (0u+0u < tiles) {
        const unsigned t = 0u+0u;
        const unsigned row=wave_col+0+lane_row16;
        Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+0),load(B+(block_col+row)*ldb+start(t)+8)};
        fB0[(t*2+0)%4]=__builtin_bit_cast(Half16,pair);
    }
    // read_B1 q+0 sub=0
    if (0u+0u < tiles) {
        const unsigned t = 0u+0u;
        const unsigned row=wave_col+16+lane_row16;
        Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+0),load(B+(block_col+row)*ldb+start(t)+8)};
        fB1[(t*2+0)%4]=__builtin_bit_cast(Half16,pair);
    }
    // read_B0 q+0 sub=1
    if (0u+0u < tiles) {
        const unsigned t = 0u+0u;
        const unsigned row=wave_col+0+lane_row16;
        Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+16),load(B+(block_col+row)*ldb+start(t)+24)};
        fB0[(t*2+1)%4]=__builtin_bit_cast(Half16,pair);
    }
    // read_B1 q+0 sub=1
    if (0u+0u < tiles) {
        const unsigned t = 0u+0u;
        const unsigned row=wave_col+16+lane_row16;
        Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+16),load(B+(block_col+row)*ldb+start(t)+24)};
        fB1[(t*2+1)%4]=__builtin_bit_cast(Half16,pair);
    }
    // read_B2 q+0 sub=0
    if (0u+0u < tiles) {
        const unsigned t = 0u+0u;
        const unsigned row=wave_col+32+lane_row16;
        Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+0),load(B+(block_col+row)*ldb+start(t)+8)};
        fB2[(t*2+0)%4]=__builtin_bit_cast(Half16,pair);
    }
    // write_A q+0 sub=0
    if (0u+0u < tiles) {
        const unsigned t = 0u+0u;
        const unsigned slot=0+(t%2)*256;
        #pragma unroll
        for(unsigned i=0;i<2;++i) {
            unsigned idx=tid+i*kThreads, row=idx/kPacks, pack=idx%kPacks;
            if (row<64) shared[slot+pack*64+swizzle(row,pack)]=copyA[t%2][i];
        }
    }
    // load_A q+2 sub=0
    if (0u+2u < tiles) {
        const unsigned t = 0u+2u;
        const unsigned slot=0+(t%2)*256;
        #pragma unroll
        for(unsigned i=0;i<2;++i) {
            unsigned idx=tid+i*kThreads, row=idx/kPacks, pack=idx%kPacks;
            if (row<64) copyA[t%2][i]=load(A+(block_row+row)*lda+start(t)+8*pack);
        }
    }
    // read_B0 q+1 sub=0
    if (0u+1u < tiles) {
        const unsigned t = 0u+1u;
        const unsigned row=wave_col+0+lane_row16;
        Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+0),load(B+(block_col+row)*ldb+start(t)+8)};
        fB0[(t*2+0)%4]=__builtin_bit_cast(Half16,pair);
    }
    // read_B1 q+1 sub=0
    if (0u+1u < tiles) {
        const unsigned t = 0u+1u;
        const unsigned row=wave_col+16+lane_row16;
        Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+0),load(B+(block_col+row)*ldb+start(t)+8)};
        fB1[(t*2+0)%4]=__builtin_bit_cast(Half16,pair);
    }
    // read_B2 q+0 sub=1
    if (0u+0u < tiles) {
        const unsigned t = 0u+0u;
        const unsigned row=wave_col+32+lane_row16;
        Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+16),load(B+(block_col+row)*ldb+start(t)+24)};
        fB2[(t*2+1)%4]=__builtin_bit_cast(Half16,pair);
    }
    // pub1 q+0 sub=0
    if (0u+0u < tiles) {
        const unsigned t = 0u+0u;
        __syncthreads();
    }
    // read_A0 q+0 sub=0
    if (0u+0u < tiles) {
        const unsigned t = 0u+0u;
        const unsigned slot=0+(t%2)*256;
        const unsigned row=wave_row+0+lane_row16;
        Half8 pair[]={shared[slot+0+swizzle(row,0)],shared[slot+64+swizzle(row,1)]};
        poolA[((t*2+0)*4+0)%3]=__builtin_bit_cast(Half16,pair);
    }
    // read_B0 q+1 sub=1
    if (0u+1u < tiles) {
        const unsigned t = 0u+1u;
        const unsigned row=wave_col+0+lane_row16;
        Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+16),load(B+(block_col+row)*ldb+start(t)+24)};
        fB0[(t*2+1)%4]=__builtin_bit_cast(Half16,pair);
    }
    // read_B1 q+1 sub=1
    if (0u+1u < tiles) {
        const unsigned t = 0u+1u;
        const unsigned row=wave_col+16+lane_row16;
        Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+16),load(B+(block_col+row)*ldb+start(t)+24)};
        fB1[(t*2+1)%4]=__builtin_bit_cast(Half16,pair);
    }
    // read_B2 q+1 sub=0
    if (0u+1u < tiles) {
        const unsigned t = 0u+1u;
        const unsigned row=wave_col+32+lane_row16;
        Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+0),load(B+(block_col+row)*ldb+start(t)+8)};
        fB2[(t*2+0)%4]=__builtin_bit_cast(Half16,pair);
    }
    for(unsigned q=0;q<tiles;q+=1) {
        // write_A q+1 sub=0
        if (q+1u < tiles) {
            const unsigned t = q+1u;
            const unsigned slot=0+(t%2)*256;
            #pragma unroll
            for(unsigned i=0;i<2;++i) {
                unsigned idx=tid+i*kThreads, row=idx/kPacks, pack=idx%kPacks;
                if (row<64) shared[slot+pack*64+swizzle(row,pack)]=copyA[t%2][i];
            }
        }
        // load_A q+3 sub=0
        if (q+3u < tiles) {
            const unsigned t = q+3u;
            const unsigned slot=0+(t%2)*256;
            #pragma unroll
            for(unsigned i=0;i<2;++i) {
                unsigned idx=tid+i*kThreads, row=idx/kPacks, pack=idx%kPacks;
                if (row<64) copyA[t%2][i]=load(A+(block_row+row)*lda+start(t)+8*pack);
            }
        }
        // read_A1 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            const unsigned slot=0+(t%2)*256;
            const unsigned row=wave_row+16+lane_row16;
            Half8 pair[]={shared[slot+0+swizzle(row,0)],shared[slot+64+swizzle(row,1)]};
            poolA[((t*2+0)*4+1)%3]=__builtin_bit_cast(Half16,pair);
        }
        // read_A2 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            const unsigned slot=0+(t%2)*256;
            const unsigned row=wave_row+32+lane_row16;
            Half8 pair[]={shared[slot+0+swizzle(row,0)],shared[slot+64+swizzle(row,1)]};
            poolA[((t*2+0)*4+2)%3]=__builtin_bit_cast(Half16,pair);
        }
        // accG0 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[0][0] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+0)%3], fB0[(t*2+0)%4], acc[0][0]);
        }
        // accG1 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[0][1] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+0)%3], fB1[(t*2+0)%4], acc[0][1]);
        }
        // accG2 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[0][2] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+0)%3], fB2[(t*2+0)%4], acc[0][2]);
        }
        // read_A3 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            const unsigned slot=0+(t%2)*256;
            const unsigned row=wave_row+48+lane_row16;
            Half8 pair[]={shared[slot+0+swizzle(row,0)],shared[slot+64+swizzle(row,1)]};
            poolA[((t*2+0)*4+3)%3]=__builtin_bit_cast(Half16,pair);
        }
        // accG3 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[1][0] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+1)%3], fB0[(t*2+0)%4], acc[1][0]);
        }
        // accG4 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[1][1] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+1)%3], fB1[(t*2+0)%4], acc[1][1]);
        }
        // accG5 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[1][2] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+1)%3], fB2[(t*2+0)%4], acc[1][2]);
        }
        // read_A0 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            const unsigned slot=0+(t%2)*256;
            const unsigned row=wave_row+0+lane_row16;
            Half8 pair[]={shared[slot+128+swizzle(row,2)],shared[slot+192+swizzle(row,3)]};
            poolA[((t*2+1)*4+0)%3]=__builtin_bit_cast(Half16,pair);
        }
        // accG6 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[2][0] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+2)%3], fB0[(t*2+0)%4], acc[2][0]);
        }
        // accG7 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[2][1] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+2)%3], fB1[(t*2+0)%4], acc[2][1]);
        }
        // accG8 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[2][2] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+2)%3], fB2[(t*2+0)%4], acc[2][2]);
        }
        // accG9 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[3][0] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+3)%3], fB0[(t*2+0)%4], acc[3][0]);
        }
        // read_B0 q+2 sub=0
        if (q+2u < tiles) {
            const unsigned t = q+2u;
            const unsigned row=wave_col+0+lane_row16;
            Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+0),load(B+(block_col+row)*ldb+start(t)+8)};
            fB0[(t*2+0)%4]=__builtin_bit_cast(Half16,pair);
        }
        // accG10 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[3][1] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+3)%3], fB1[(t*2+0)%4], acc[3][1]);
        }
        // read_B1 q+2 sub=0
        if (q+2u < tiles) {
            const unsigned t = q+2u;
            const unsigned row=wave_col+16+lane_row16;
            Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+0),load(B+(block_col+row)*ldb+start(t)+8)};
            fB1[(t*2+0)%4]=__builtin_bit_cast(Half16,pair);
        }
        // accG11 q+0 sub=0
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[3][2] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+0)*4+3)%3], fB2[(t*2+0)%4], acc[3][2]);
        }
        // read_B2 q+1 sub=1
        if (q+1u < tiles) {
            const unsigned t = q+1u;
            const unsigned row=wave_col+32+lane_row16;
            Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+16),load(B+(block_col+row)*ldb+start(t)+24)};
            fB2[(t*2+1)%4]=__builtin_bit_cast(Half16,pair);
        }
        // read_A1 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            const unsigned slot=0+(t%2)*256;
            const unsigned row=wave_row+16+lane_row16;
            Half8 pair[]={shared[slot+128+swizzle(row,2)],shared[slot+192+swizzle(row,3)]};
            poolA[((t*2+1)*4+1)%3]=__builtin_bit_cast(Half16,pair);
        }
        // read_A2 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            const unsigned slot=0+(t%2)*256;
            const unsigned row=wave_row+32+lane_row16;
            Half8 pair[]={shared[slot+128+swizzle(row,2)],shared[slot+192+swizzle(row,3)]};
            poolA[((t*2+1)*4+2)%3]=__builtin_bit_cast(Half16,pair);
        }
        // accG0 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[0][0] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+0)%3], fB0[(t*2+1)%4], acc[0][0]);
        }
        // accG1 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[0][1] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+0)%3], fB1[(t*2+1)%4], acc[0][1]);
        }
        // accG2 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[0][2] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+0)%3], fB2[(t*2+1)%4], acc[0][2]);
        }
        // read_A3 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            const unsigned slot=0+(t%2)*256;
            const unsigned row=wave_row+48+lane_row16;
            Half8 pair[]={shared[slot+128+swizzle(row,2)],shared[slot+192+swizzle(row,3)]};
            poolA[((t*2+1)*4+3)%3]=__builtin_bit_cast(Half16,pair);
        }
        // pub1 q+1 sub=0
        if (q+1u < tiles) {
            const unsigned t = q+1u;
            __syncthreads();
        }
        // accG3 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[1][0] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+1)%3], fB0[(t*2+1)%4], acc[1][0]);
        }
        // accG4 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[1][1] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+1)%3], fB1[(t*2+1)%4], acc[1][1]);
        }
        // accG5 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[1][2] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+1)%3], fB2[(t*2+1)%4], acc[1][2]);
        }
        // read_A0 q+1 sub=0
        if (q+1u < tiles) {
            const unsigned t = q+1u;
            const unsigned slot=0+(t%2)*256;
            const unsigned row=wave_row+0+lane_row16;
            Half8 pair[]={shared[slot+0+swizzle(row,0)],shared[slot+64+swizzle(row,1)]};
            poolA[((t*2+0)*4+0)%3]=__builtin_bit_cast(Half16,pair);
        }
        // accG6 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[2][0] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+2)%3], fB0[(t*2+1)%4], acc[2][0]);
        }
        // accG7 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[2][1] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+2)%3], fB1[(t*2+1)%4], acc[2][1]);
        }
        // accG8 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[2][2] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+2)%3], fB2[(t*2+1)%4], acc[2][2]);
        }
        // accG9 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[3][0] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+3)%3], fB0[(t*2+1)%4], acc[3][0]);
        }
        // read_B0 q+2 sub=1
        if (q+2u < tiles) {
            const unsigned t = q+2u;
            const unsigned row=wave_col+0+lane_row16;
            Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+16),load(B+(block_col+row)*ldb+start(t)+24)};
            fB0[(t*2+1)%4]=__builtin_bit_cast(Half16,pair);
        }
        // accG10 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[3][1] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+3)%3], fB1[(t*2+1)%4], acc[3][1]);
        }
        // read_B1 q+2 sub=1
        if (q+2u < tiles) {
            const unsigned t = q+2u;
            const unsigned row=wave_col+16+lane_row16;
            Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+16),load(B+(block_col+row)*ldb+start(t)+24)};
            fB1[(t*2+1)%4]=__builtin_bit_cast(Half16,pair);
        }
        // accG11 q+0 sub=1
        if (q+0u < tiles) {
            const unsigned t = q+0u;
            acc[3][2] = __builtin_amdgcn_wmma_f32_16x16x16_f16_w32(poolA[((t*2+1)*4+3)%3], fB2[(t*2+1)%4], acc[3][2]);
        }
        // read_B2 q+2 sub=0
        if (q+2u < tiles) {
            const unsigned t = q+2u;
            const unsigned row=wave_col+32+lane_row16;
            Half8 pair[]={load(B+(block_col+row)*ldb+start(t)+0),load(B+(block_col+row)*ldb+start(t)+8)};
            fB2[(t*2+0)%4]=__builtin_bit_cast(Half16,pair);
        }
    }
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
