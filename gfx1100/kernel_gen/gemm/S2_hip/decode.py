"""Readable HIP reference for a single frozen small-M RCR or RRR plan."""


def render(plan):
    plan.validate()
    p = plan.problem
    types = {"fp16": "_Float16", "bf16": "__bf16", "fp32": "float"}
    if p.layout == "rrr":
        return _rrr(plan, types)
    return f"""#include <hip/hip_runtime.h>

// Geometry and types. Every group of Lanes consumes TileK contiguous elements.
constexpr unsigned Lanes = {plan.lanes};
constexpr unsigned Columns = {plan.columns};
constexpr unsigned Parts = {plan.parts};
constexpr unsigned Width = Columns * Parts;
constexpr unsigned TileK = Lanes * 8;
constexpr unsigned Threads = {plan.threads};
constexpr unsigned TileN = Threads / Lanes * Columns;
constexpr unsigned Unroll = {plan.unroll};
using Input = {types[p.dtype]};
using Output = {types[p.output]};
using Pack = unsigned __attribute__((ext_vector_type(4)));
using Result = Output __attribute__((ext_vector_type(Width)));
static_assert(sizeof(Pack) == 16 && sizeof(Result) == 16);

// Addressing in elements. Each lane loads an eight-element K vector.
__device__ __forceinline__ const Input* addr_a(const Input* a, unsigned row, unsigned lda, unsigned k) {{
    return a + size_t(row) * lda + k;
}}
__device__ __forceinline__ const Input* addr_b(const Input* b, unsigned col, unsigned ldb, unsigned k) {{
    return b + size_t(col) * ldb + k;
}}
__device__ __forceinline__ Output* addr_c(Output* c, unsigned row, unsigned ldc, unsigned col) {{
    return c + size_t(row) * ldc + col;
}}

// Data movement.
__device__ __forceinline__ Pack load_pack(const Input* src) {{
    Pack pack;
    __builtin_memcpy(&pack, __builtin_assume_aligned(src, 16), sizeof(pack));
    return pack;
}}

// Arithmetic. Packed halves share a single FP32 dot-product accumulator.
__device__ __forceinline__ float dot8(Pack a, Pack b, float acc) {{
#pragma unroll
    for (unsigned word = 0; word < 4; ++word) {{
        asm("v_dot2_f32_{'f16' if p.dtype == 'fp16' else 'bf16'} %0, %1, %2, %3"
            : "=v"(acc) : "v"(a[word]), "v"(b[word]), "v"(acc));
    }}
    return acc;
}}

// A DPP row has 16 lanes. XOR masks never cross a subgroup boundary.
__device__ __forceinline__ float reduce(float x) {{
{_butterfly(plan.lanes)}
    return x;
}}

// Writeback. Split vectors gather subgroup leaders before narrowing once.
__device__ __forceinline__ void publish(Output* dst, float (&sums)[Columns]) {{
    Result result;
#pragma unroll
    for (unsigned col = 0; col < Columns; ++col) {{
        const float sum = reduce(sums[col]);
#pragma unroll
        for (unsigned part = 0; part < Parts; ++part) {{
            float value = sum;
            if constexpr (Parts > 1) {{
                unsigned bits = __builtin_amdgcn_readlane(__float_as_uint(sum), part * Lanes);
                value = __uint_as_float(bits);
            }}
            result[part * Columns + col] = static_cast<Output>(value);
        }}
    }}
    if (threadIdx.x % (Parts * Lanes) == 0) {{
        __builtin_memcpy(__builtin_assume_aligned(dst, 16), &result, sizeof(result));
    }}
}}

// Entry and K traversal. A pack is shared across Columns B vectors.
extern "C" __global__ __launch_bounds__(Threads)
void {plan.symbol}(const Input* a, const Input* b, Output* c,
                 unsigned m, unsigned n, unsigned k, unsigned lda, unsigned ldb, unsigned ldc) {{
    if (m != {p.m} || n != {p.n} || k != {p.k} || lda != {p.lda} || ldb != {p.ldb} || ldc != {p.ldc} ||
        blockDim.x != Threads || gridDim.x != {plan.grid}) {{
        return;
    }}
    const unsigned row = blockIdx.x / {plan.row_tiles};
    const unsigned col = blockIdx.x % {plan.row_tiles} * TileN + threadIdx.x / Lanes * Columns;
    if (col >= n) {{
        return;
    }}
    float sums[Columns] = {{}};
#pragma unroll 1
    for (unsigned base = 0; base < k; base += Unroll * TileK) {{
#pragma unroll
        for (unsigned j = 0; j < Unroll; ++j) {{
            const unsigned offset = base + j * TileK + threadIdx.x % Lanes * 8;
            const Pack x = load_pack(addr_a(a, row, lda, offset));
#pragma unroll
            for (unsigned i = 0; i < Columns; ++i) {{
                const Pack y = load_pack(addr_b(b, col + i, ldb, offset));
                sums[i] = dot8(x, y, sums[i]);
            }}
        }}
    }}
    publish(addr_c(c, row, ldc, col - col % Width), sums);
}}
"""


def _butterfly(lanes):
    return "\n".join(
        f"    x += __uint_as_float(__builtin_amdgcn_mov_dpp(__float_as_uint(x), "
        f"0x{0x160 + (1 << bit):x}, 15, 15, false));"
        for bit in range(lanes.bit_length()-1)
    )


def _rrr(plan, types):
    p = plan.problem
    prefix = f"""#include <hip/hip_runtime.h>
using Input = {types[p.dtype]};
using Output = {types[p.output]};
using Vec = Input __attribute__((ext_vector_type({4 if p.outer else 8})));
using Result = Output __attribute__((ext_vector_type({p.width})));
static_assert(sizeof(Vec)==16 && sizeof(Result)==16);
__device__ __forceinline__ Vec load(const Input* ptr) {{
    Vec v;
    __builtin_memcpy(&v, __builtin_assume_aligned(ptr, 16), 16);
    return v;
}}
__device__ __forceinline__ float reduce(float x) {{
{_butterfly(plan.lanes)}
    return x;
}}
extern "C" __global__ __launch_bounds__({plan.threads})
void {plan.symbol}(const Input* a, const Input* b, Output* c,
                 unsigned m, unsigned n, unsigned k, unsigned lda, unsigned ldb, unsigned ldc) {{
    if (m != {p.m} || n != {p.n} || k != {p.k} || lda != {p.lda} || ldb != {p.ldb} || ldc != {p.ldc} ||
        blockDim.x != {plan.threads} || gridDim.x != {plan.grid}) return;
    const unsigned group = blockIdx.x / {plan.row_tiles};
    const unsigned col = blockIdx.x % {plan.row_tiles} * {plan.tile_n} + threadIdx.x / {plan.lanes} * {plan.columns};
"""
    if p.outer:
        if p.n == 1:
            return prefix + """
    if (col >= m) return;
    Result y = load(a + col) * b[0];
    __builtin_memcpy(__builtin_assume_aligned(c + col, 16), &y, 16);
}
"""
        return prefix + f"""
    if (col >= n) return;
    Vec y = load(b + col);
    {"Vec x = load(a + group*4);" if p.m > 1 else ""}
#pragma unroll
    for (unsigned i=0; i<{min(4,p.m)}; ++i) {{
        Result z = y * {"x[i]" if p.m > 1 else "a[0]"};
        __builtin_memcpy(__builtin_assume_aligned(c + (group*4+i)*ldc + col, 16), &z, 16);
    }}
}}
"""
    return prefix + f"""
    if (col >= n) return;
    float sums[8] = {{}};
#pragma unroll 1
    for (unsigned base=threadIdx.x % {plan.lanes} * 8; base<k; base+={plan.tile_k}) {{
        Vec x = load(a + group*lda + base);
#pragma unroll
        for (unsigned j=0; j<8; ++j) {{
            Vec y = load(b + (base+j)*ldb + col);
#pragma unroll
            for (unsigned i=0; i<8; ++i)
                sums[i] = __builtin_fmaf(float(x[j]), float(y[i]), sums[i]);
        }}
    }}
#pragma unroll
    for (unsigned part=0; part<{8//p.width}; ++part) {{
        Result z;
#pragma unroll
        for (unsigned i=0; i<{p.width}; ++i)
            z[i] = Output(reduce(sums[part*{p.width}+i]));
        if (threadIdx.x % {plan.lanes} == 0)
            __builtin_memcpy(__builtin_assume_aligned(c + group*ldc + col + part*{p.width}, 16), &z, 16);
    }}
}}
"""
