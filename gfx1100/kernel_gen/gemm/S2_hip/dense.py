"""Standalone HIP WMMA reference for the fixed dense ABI."""


def render(plan):
    plan.validate()
    p = plan.problem
    t, op = ("_Float16", "f16") if p.dtype == "fp16" else ("short", "bf16")
    store = """
        __builtin_memcpy(out, &z, 32);"""
    if p.output != "fp32":
        cvt = ("__builtin_bit_cast(unsigned short, (_Float16)z[e])"
               if p.output == "fp16" else "round_bf16(z[e])")
        store = """
        Pack packed;
#pragma unroll
        for (int e=0;e<8;++e) packed[e] = """ + cvt + """;
        *out = packed;"""
    b = """
#pragma unroll
        for(int j=0;j<C;++j)
            b[j]=fetch(B,(col+16*j+perm)*ldb+k);"""
    if plan.rrr:
        b = """
        // One participating lane transposes an 8x8 block and publishes 8 columns.
        __shared__ Pack tile[THREADS/32][2*DEPTH][C*16];
        unsigned step=(k/16)%DEPTH;
        if(!step && lane<4*C*DEPTH) {
            Pack rows[8];
            unsigned halfk=lane/(2*C), n8=(lane%(2*C))*8;
#pragma unroll
            for(int i=0;i<8;++i) rows[i]=B[((k+halfk*8+i)*ldb+col+n8)/8];
#pragma unroll
            for(int j=0;j<8;++j) {
                Pack result;
#pragma unroll
                for(int i=0;i<8;++i) result[i]=rows[i][j];
                tile[wave][halfk][n8+j]=result;
            }
        }
        __syncthreads();
#pragma unroll
        for(int j=0;j<C;++j) {
            Pack both[2]={tile[wave][2*step][16*j+perm],tile[wave][2*step+1][16*j+perm]};
            __builtin_memcpy(&b[j],both,32);
        }
        __syncthreads();"""
    k_loop = "for(unsigned k=0;k<K;k+=16) {"
    if plan.stagger_k:
        k_loop = f"""for(unsigned step=0;step<K;step+=16) {{
        unsigned k=(step+stripe%(N/{plan.bn})*{plan.stagger_k})&(K-1);"""
    return f"""#include <hip/hip_runtime.h>
using Pack = unsigned short __attribute__((ext_vector_type(8)));
using Frag = {t} __attribute__((ext_vector_type(16)));
using Acc = float __attribute__((ext_vector_type(8)));
constexpr unsigned R={plan.rows}, C={plan.cols}, THREADS={plan.threads}, DEPTH={plan.depth};
__device__ __forceinline__ unsigned short round_bf16(float f) {{
    unsigned u=__builtin_bit_cast(unsigned,f);
    return ((u&0x7fffffff)>0x7f800000 ? u|0x400000 : u+0x7fff+((u>>16)&1))>>16;
}}
__device__ __forceinline__ Frag fetch(const Pack *base, unsigned index) {{
    Frag fragment;
    __builtin_memcpy(&fragment,base+index/8,32);
    return fragment;
}}
extern "C" __global__ __launch_bounds__(THREADS)
void {plan.symbol}(const Pack *A,const Pack *B,Pack *D,unsigned M,unsigned N,
                  unsigned K,unsigned lda,unsigned ldb,unsigned ldc) {{
    if(M!={p.m} || N!={p.n} || K!={p.k} || lda!={p.lda} || ldb!={p.ldb} || ldc!={p.ldc}) return;
    unsigned wave=threadIdx.x/32,lane=threadIdx.x%32,l=lane%16,perm=l/2+8*(l%2);
    unsigned stripe=blockIdx.x/{plan.group_m};
    unsigned tile_m=stripe/(N/{plan.bn})*{plan.group_m}+blockIdx.x%{plan.group_m};
    unsigned row=tile_m*{plan.bm}+wave/{plan.waves_n}*R*16;
    unsigned col=stripe%(N/{plan.bn})*{plan.bn}+wave%{plan.waves_n}*C*16;
    Acc acc[R][C]={{}};
#pragma unroll {plan.depth}
    {k_loop}
        Frag a[R], b[C];
#pragma unroll
        for(int i=0;i<R;++i) a[i]=fetch(A,(row+i*16+l)*lda+k);
        {b}
#pragma unroll
        for(int i=0;i<R;++i)
#pragma unroll
            for(int j=0;j<C;++j)
                acc[i][j]=__builtin_amdgcn_wmma_f32_16x16x16_{op}_w32(b[j],a[i],acc[i][j]);
    }}
#pragma unroll
    for(int i=0;i<R;++i)
#pragma unroll
    for(int j=0;j<C;++j) {{
        Acc z=acc[i][j];
        Pack *out=D+((row+16*i+l)*ldc+col+16*j+8*(lane/16))/{16//p.size};
        {store}
    }}
}}
"""
