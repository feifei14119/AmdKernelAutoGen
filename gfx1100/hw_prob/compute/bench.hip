// gfx1100 compute microbenchmark. Prints one JSON object per line.
// DEVICE then one RESULT per op. Wall time is hipEventElapsedTime.
// Single-wave ticks come from HW_REG_SHADER_CYCLES (20-bit shader counter).
#include <hip/hip_runtime.h>

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>

typedef float f32x8 __attribute__((ext_vector_type(8)));
typedef uint32_t u32x8 __attribute__((ext_vector_type(8)));
typedef uint32_t u32x4 __attribute__((ext_vector_type(4)));

#define HIP(x)                                                                 \
    do {                                                                       \
        hipError_t _e = (x);                                                   \
        if (_e != hipSuccess) {                                                \
            std::fprintf(stderr, "%s: %s\n", #x, hipGetErrorString(_e));       \
            return 2;                                                          \
        }                                                                      \
    } while (0)

__device__ __forceinline__ uint32_t shader_cycles() {
    uint32_t v = 0;
    asm volatile("s_getreg_b32 %0, hwreg(HW_REG_SHADER_CYCLES)" : "=s"(v));
    return v;
}

__device__ __forceinline__ uint32_t cycles_since(uint32_t t0) {
    return (shader_cycles() - t0) & 0xFFFFFu;
}

__global__ void k_fp32(uint32_t iters, float* sink, uint32_t* ticks) {
    float a = 1.0001f + float(threadIdx.x & 15) * 0.001f;
    float b = 0.9999f;
    float r0 = a, r1 = a, r2 = a, r3 = a, r4 = a, r5 = a, r6 = a, r7 = a;
    float r8 = a, r9 = a, r10 = a, r11 = a, r12 = a, r13 = a, r14 = a, r15 = a;
    uint32_t t0 = (blockIdx.x == 0 && threadIdx.x == 0) ? shader_cycles() : 0;
    for (uint32_t i = 0; i < iters; ++i) {
        asm volatile(
            "v_fma_f32 %0, %16, %17, %0\n v_fma_f32 %1, %16, %17, %1\n"
            "v_fma_f32 %2, %16, %17, %2\n v_fma_f32 %3, %16, %17, %3\n"
            "v_fma_f32 %4, %16, %17, %4\n v_fma_f32 %5, %16, %17, %5\n"
            "v_fma_f32 %6, %16, %17, %6\n v_fma_f32 %7, %16, %17, %7\n"
            "v_fma_f32 %8, %16, %17, %8\n v_fma_f32 %9, %16, %17, %9\n"
            "v_fma_f32 %10, %16, %17, %10\n v_fma_f32 %11, %16, %17, %11\n"
            "v_fma_f32 %12, %16, %17, %12\n v_fma_f32 %13, %16, %17, %13\n"
            "v_fma_f32 %14, %16, %17, %14\n v_fma_f32 %15, %16, %17, %15\n"
            : "+v"(r0), "+v"(r1), "+v"(r2), "+v"(r3), "+v"(r4), "+v"(r5), "+v"(r6), "+v"(r7),
              "+v"(r8), "+v"(r9), "+v"(r10), "+v"(r11), "+v"(r12), "+v"(r13), "+v"(r14), "+v"(r15)
            : "v"(a), "v"(b));
    }
    if (blockIdx.x == 0 && threadIdx.x == 0) ticks[0] = cycles_since(t0);
    if (threadIdx.x == 0)
        sink[blockIdx.x] = r0 + r1 + r2 + r3 + r4 + r5 + r6 + r7 + r8 + r9 + r10 + r11 + r12 + r13 + r14 + r15;
}

__global__ void k_dual(uint32_t iters, float* sink, uint32_t* ticks) {
    register float r0 asm("v0") = 1.0001f;
    register float r1 asm("v1") = 1.0002f;
    register float r2 asm("v2") = 1.0003f;
    register float r3 asm("v3") = 1.0004f;
    register float r4 asm("v4") = 1.0005f;
    register float r5 asm("v5") = 1.0006f;
    register float r6 asm("v6") = 1.0007f;
    register float r7 asm("v7") = 1.0008f;
    register float a0 asm("v8") = 0.9999f;
    register float b0 asm("v9") = 0.0001f;
    register float a1 asm("v10") = 0.9998f;
    register float b1 asm("v11") = 0.0002f;
    uint32_t t0 = (blockIdx.x == 0 && threadIdx.x == 0) ? shader_cycles() : 0;
    for (uint32_t i = 0; i < iters; ++i) {
        asm volatile(
            "v_dual_fmac_f32 v0, v8, v9 :: v_dual_fmac_f32 v1, v10, v11\n"
            "v_dual_fmac_f32 v2, v8, v9 :: v_dual_fmac_f32 v3, v10, v11\n"
            "v_dual_fmac_f32 v4, v8, v9 :: v_dual_fmac_f32 v5, v10, v11\n"
            "v_dual_fmac_f32 v6, v8, v9 :: v_dual_fmac_f32 v7, v10, v11\n"
            "v_dual_fmac_f32 v0, v8, v9 :: v_dual_fmac_f32 v1, v10, v11\n"
            "v_dual_fmac_f32 v2, v8, v9 :: v_dual_fmac_f32 v3, v10, v11\n"
            "v_dual_fmac_f32 v4, v8, v9 :: v_dual_fmac_f32 v5, v10, v11\n"
            "v_dual_fmac_f32 v6, v8, v9 :: v_dual_fmac_f32 v7, v10, v11\n"
            : "+v"(r0), "+v"(r1), "+v"(r2), "+v"(r3), "+v"(r4), "+v"(r5), "+v"(r6), "+v"(r7)
            : "v"(a0), "v"(b0), "v"(a1), "v"(b1));
    }
    if (blockIdx.x == 0 && threadIdx.x == 0) ticks[0] = cycles_since(t0);
    if (threadIdx.x == 0) sink[blockIdx.x] = r0 + r1 + r2 + r3 + r4 + r5 + r6 + r7;
}

__global__ void k_fp16(uint32_t iters, float* sink, uint32_t* ticks) {
    uint32_t a = 0x3C003C00u;
    uint32_t b = 0x38003800u;
    uint32_t r0 = a, r1 = a, r2 = a, r3 = a, r4 = a, r5 = a, r6 = a, r7 = a;
    uint32_t r8 = a, r9 = a, r10 = a, r11 = a, r12 = a, r13 = a, r14 = a, r15 = a;
    uint32_t t0 = (blockIdx.x == 0 && threadIdx.x == 0) ? shader_cycles() : 0;
    for (uint32_t i = 0; i < iters; ++i) {
        asm volatile(
            "v_pk_fma_f16 %0, %16, %17, %0\n v_pk_fma_f16 %1, %16, %17, %1\n"
            "v_pk_fma_f16 %2, %16, %17, %2\n v_pk_fma_f16 %3, %16, %17, %3\n"
            "v_pk_fma_f16 %4, %16, %17, %4\n v_pk_fma_f16 %5, %16, %17, %5\n"
            "v_pk_fma_f16 %6, %16, %17, %6\n v_pk_fma_f16 %7, %16, %17, %7\n"
            "v_pk_fma_f16 %8, %16, %17, %8\n v_pk_fma_f16 %9, %16, %17, %9\n"
            "v_pk_fma_f16 %10, %16, %17, %10\n v_pk_fma_f16 %11, %16, %17, %11\n"
            "v_pk_fma_f16 %12, %16, %17, %12\n v_pk_fma_f16 %13, %16, %17, %13\n"
            "v_pk_fma_f16 %14, %16, %17, %14\n v_pk_fma_f16 %15, %16, %17, %15\n"
            : "+v"(r0), "+v"(r1), "+v"(r2), "+v"(r3), "+v"(r4), "+v"(r5), "+v"(r6), "+v"(r7),
              "+v"(r8), "+v"(r9), "+v"(r10), "+v"(r11), "+v"(r12), "+v"(r13), "+v"(r14), "+v"(r15)
            : "v"(a), "v"(b));
    }
    if (blockIdx.x == 0 && threadIdx.x == 0) ticks[0] = cycles_since(t0);
    if (threadIdx.x == 0)
        sink[blockIdx.x] = float(r0 ^ r1 ^ r2 ^ r3 ^ r4 ^ r5 ^ r6 ^ r7 ^ r8 ^ r9 ^ r10 ^ r11 ^ r12 ^ r13 ^ r14 ^ r15);
}

__global__ void k_i8(uint32_t iters, float* sink, uint32_t* ticks) {
    uint32_t a = 0x01020304u, b = 0x01010101u;
    uint32_t r0 = 1, r1 = 2, r2 = 3, r3 = 4, r4 = 5, r5 = 6, r6 = 7, r7 = 8;
    uint32_t r8 = 9, r9 = 10, r10 = 11, r11 = 12, r12 = 13, r13 = 14, r14 = 15, r15 = 16;
    uint32_t t0 = (blockIdx.x == 0 && threadIdx.x == 0) ? shader_cycles() : 0;
    for (uint32_t i = 0; i < iters; ++i) {
        asm volatile(
            "v_dot4_i32_iu8 %0, %16, %17, %0\n v_dot4_i32_iu8 %1, %16, %17, %1\n"
            "v_dot4_i32_iu8 %2, %16, %17, %2\n v_dot4_i32_iu8 %3, %16, %17, %3\n"
            "v_dot4_i32_iu8 %4, %16, %17, %4\n v_dot4_i32_iu8 %5, %16, %17, %5\n"
            "v_dot4_i32_iu8 %6, %16, %17, %6\n v_dot4_i32_iu8 %7, %16, %17, %7\n"
            "v_dot4_i32_iu8 %8, %16, %17, %8\n v_dot4_i32_iu8 %9, %16, %17, %9\n"
            "v_dot4_i32_iu8 %10, %16, %17, %10\n v_dot4_i32_iu8 %11, %16, %17, %11\n"
            "v_dot4_i32_iu8 %12, %16, %17, %12\n v_dot4_i32_iu8 %13, %16, %17, %13\n"
            "v_dot4_i32_iu8 %14, %16, %17, %14\n v_dot4_i32_iu8 %15, %16, %17, %15\n"
            : "+v"(r0), "+v"(r1), "+v"(r2), "+v"(r3), "+v"(r4), "+v"(r5), "+v"(r6), "+v"(r7),
              "+v"(r8), "+v"(r9), "+v"(r10), "+v"(r11), "+v"(r12), "+v"(r13), "+v"(r14), "+v"(r15)
            : "v"(a), "v"(b));
    }
    if (blockIdx.x == 0 && threadIdx.x == 0) ticks[0] = cycles_since(t0);
    if (threadIdx.x == 0)
        sink[blockIdx.x] = float(r0 + r1 + r2 + r3 + r4 + r5 + r6 + r7 + r8 + r9 + r10 + r11 + r12 + r13 + r14 + r15);
}

__global__ void k_wmma_f16(uint32_t iters, float* sink, uint32_t* ticks) {
    u32x8 a = {0x3C003C00u, 0x3C003C00u, 0x3C003C00u, 0x3C003C00u,
               0x3C003C00u, 0x3C003C00u, 0x3C003C00u, 0x3C003C00u};
    u32x8 b = {0x38003800u, 0x38003800u, 0x38003800u, 0x38003800u,
               0x38003800u, 0x38003800u, 0x38003800u, 0x38003800u};
    f32x8 c0 = {}, c1 = {}, c2 = {}, c3 = {};
    uint32_t t0 = (blockIdx.x == 0 && threadIdx.x == 0) ? shader_cycles() : 0;
    for (uint32_t i = 0; i < iters; ++i) {
        asm volatile(
            "v_wmma_f32_16x16x16_f16 %0, %4, %5, %0\n"
            "v_wmma_f32_16x16x16_f16 %1, %4, %5, %1\n"
            "v_wmma_f32_16x16x16_f16 %2, %4, %5, %2\n"
            "v_wmma_f32_16x16x16_f16 %3, %4, %5, %3\n"
            "v_wmma_f32_16x16x16_f16 %0, %4, %5, %0\n"
            "v_wmma_f32_16x16x16_f16 %1, %4, %5, %1\n"
            "v_wmma_f32_16x16x16_f16 %2, %4, %5, %2\n"
            "v_wmma_f32_16x16x16_f16 %3, %4, %5, %3\n"
            : "+v"(c0), "+v"(c1), "+v"(c2), "+v"(c3)
            : "v"(a), "v"(b));
    }
    if (blockIdx.x == 0 && threadIdx.x == 0) ticks[0] = cycles_since(t0);
    if (threadIdx.x == 0) sink[blockIdx.x] = c0[0] + c1[0] + c2[0] + c3[0];
}

__global__ void k_wmma_bf16(uint32_t iters, float* sink, uint32_t* ticks) {
    u32x8 a = {0x3F803F80u, 0x3F803F80u, 0x3F803F80u, 0x3F803F80u,
               0x3F803F80u, 0x3F803F80u, 0x3F803F80u, 0x3F803F80u};
    u32x8 b = a;
    f32x8 c0 = {}, c1 = {}, c2 = {}, c3 = {};
    uint32_t t0 = (blockIdx.x == 0 && threadIdx.x == 0) ? shader_cycles() : 0;
    for (uint32_t i = 0; i < iters; ++i) {
        asm volatile(
            "v_wmma_f32_16x16x16_bf16 %0, %4, %5, %0\n"
            "v_wmma_f32_16x16x16_bf16 %1, %4, %5, %1\n"
            "v_wmma_f32_16x16x16_bf16 %2, %4, %5, %2\n"
            "v_wmma_f32_16x16x16_bf16 %3, %4, %5, %3\n"
            "v_wmma_f32_16x16x16_bf16 %0, %4, %5, %0\n"
            "v_wmma_f32_16x16x16_bf16 %1, %4, %5, %1\n"
            "v_wmma_f32_16x16x16_bf16 %2, %4, %5, %2\n"
            "v_wmma_f32_16x16x16_bf16 %3, %4, %5, %3\n"
            : "+v"(c0), "+v"(c1), "+v"(c2), "+v"(c3)
            : "v"(a), "v"(b));
    }
    if (blockIdx.x == 0 && threadIdx.x == 0) ticks[0] = cycles_since(t0);
    if (threadIdx.x == 0) sink[blockIdx.x] = c0[0] + c1[0] + c2[0] + c3[0];
}

__global__ void k_wmma_i8(uint32_t iters, float* sink, uint32_t* ticks) {
    u32x4 a = {0x01010101u, 0x01010101u, 0x01010101u, 0x01010101u};
    u32x4 b = a;
    f32x8 c0 = {}, c1 = {}, c2 = {}, c3 = {};
    uint32_t t0 = (blockIdx.x == 0 && threadIdx.x == 0) ? shader_cycles() : 0;
    for (uint32_t i = 0; i < iters; ++i) {
        asm volatile(
            "v_wmma_i32_16x16x16_iu8 %0, %4, %5, %0\n"
            "v_wmma_i32_16x16x16_iu8 %1, %4, %5, %1\n"
            "v_wmma_i32_16x16x16_iu8 %2, %4, %5, %2\n"
            "v_wmma_i32_16x16x16_iu8 %3, %4, %5, %3\n"
            "v_wmma_i32_16x16x16_iu8 %0, %4, %5, %0\n"
            "v_wmma_i32_16x16x16_iu8 %1, %4, %5, %1\n"
            "v_wmma_i32_16x16x16_iu8 %2, %4, %5, %2\n"
            "v_wmma_i32_16x16x16_iu8 %3, %4, %5, %3\n"
            : "+v"(c0), "+v"(c1), "+v"(c2), "+v"(c3)
            : "v"(a), "v"(b));
    }
    if (blockIdx.x == 0 && threadIdx.x == 0) ticks[0] = cycles_since(t0);
    if (threadIdx.x == 0) sink[blockIdx.x] = c0[0] + c1[0] + c2[0] + c3[0];
}

using Kernel = void (*)(uint32_t, float*, uint32_t*);

enum class AccOp { Fma, F16, BF16, I8 };

// Measure one RAW chain in shader cycles. Reuse exactly the same destination
// register(s) as the accumulator operand on the following instruction.
template <AccOp op, int N>
__global__ void k_acc_reuse(uint32_t* ticks) {
    uint32_t start, end;
#define TIME_ACC(instruction, acc, a, b) asm volatile( \
        "s_getreg_b32 %[start], hwreg(HW_REG_SHADER_CYCLES)\n" \
        ".rept %c[n]\n " instruction " %[d], %[a0], %[b0], %[d]\n .endr\n" \
        "s_getreg_b32 %[end], hwreg(HW_REG_SHADER_CYCLES)" \
        : [start]"=&s"(start), [end]"=s"(end), [d]"+&v"(acc) \
        : [n]"n"(N), [a0]"v"(a), [b0]"v"(b) : "memory")
    if constexpr (op == AccOp::Fma) {
        float acc = 1.0f;
        TIME_ACC("v_fma_f32", acc, 0.5f, 0.5f);
    } else if constexpr (op == AccOp::I8) {
        u32x4 input{};
        u32x8 acc{};
        TIME_ACC("v_wmma_i32_16x16x16_iu8", acc, input, input);
    } else {
        u32x8 input{};
        f32x8 acc{};
        if constexpr (op == AccOp::F16) TIME_ACC("v_wmma_f32_16x16x16_f16", acc, input, input);
        else TIME_ACC("v_wmma_f32_16x16x16_bf16", acc, input, input);
    }
#undef TIME_ACC
    if (threadIdx.x == 0) ticks[0] = (end - start) & 0xFFFFFu;
}

using AccKernel = void (*)(uint32_t*);

static int measure_acc_reuse(AccKernel short_run, AccKernel long_run, uint32_t* ticks, double& cycles) {
    auto sample = [&](AccKernel kernel, uint32_t& result) -> int {
        hipLaunchKernelGGL(kernel, dim3(1), dim3(32), 0, 0, ticks);
        HIP(hipGetLastError());
        HIP(hipMemcpy(&result, ticks, sizeof(result), hipMemcpyDeviceToHost));
        return 0;
    };
    uint32_t low, high;
    if (sample(long_run, high)) return 2;
    std::array<double, 7> slopes;
    for (double& slope : slopes) {
        if (sample(short_run, low) || sample(long_run, high)) return 2;
        slope = (double(high) - low) / 64;
    }
    std::sort(slopes.begin(), slopes.end());
    cycles = slopes[slopes.size() / 2];
    return 0;
}

struct Op {
    const char* name;
    const char* isa;
    Kernel fn;
    uint32_t inst_per_iter;
    double ops_per_inst;  // per wave, not per lane
    AccKernel acc32 = nullptr;
    AccKernel acc96 = nullptr;
    double acc_cycles = 0;
};

static int pick_gfx1100() {
    int n = 0;
    HIP(hipGetDeviceCount(&n));
    for (int i = 0; i < n; ++i) {
        hipDeviceProp_t p{};
        HIP(hipGetDeviceProperties(&p, i));
        if (std::strncmp(p.gcnArchName, "gfx1100", 7) == 0) {
            HIP(hipSetDevice(i));
            std::printf(
                "DEVICE {\"index\":%d,\"name\":\"%s\",\"arch\":\"%s\","
                "\"multiprocessor\":%d,\"warp\":%d,\"clock_khz\":%d}\n",
                i, p.name, p.gcnArchName, p.multiProcessorCount, p.warpSize, p.clockRate);
            std::fflush(stdout);
            return 0;
        }
    }
    std::fprintf(stderr, "no gfx1100 device\n");
    return 2;
}

static int bench_one(const Op& op, uint32_t grid, uint32_t block, uint32_t waves_per_block, double target_ms) {
    float* sink = nullptr;
    uint32_t* ticks = nullptr;
    HIP(hipMalloc(&sink, grid * sizeof(float)));
    HIP(hipMalloc(&ticks, sizeof(uint32_t)));

    hipLaunchKernelGGL(op.fn, dim3(1), dim3(32), 0, 0, 32u, sink, ticks);
    HIP(hipGetLastError());
    HIP(hipDeviceSynchronize());
    hipLaunchKernelGGL(op.fn, dim3(1), dim3(32), 0, 0, 64u, sink, ticks);
    HIP(hipGetLastError());
    HIP(hipDeviceSynchronize());
    uint32_t single = 0;
    HIP(hipMemcpy(&single, ticks, sizeof(single), hipMemcpyDeviceToHost));
    double cyc_per_inst = double(single) / (64.0 * double(op.inst_per_iter));

    hipEvent_t ev0, ev1;
    HIP(hipEventCreate(&ev0));
    HIP(hipEventCreate(&ev1));
    uint32_t iters = 2000u;
    float trial_ms = 0;
    for (int scale = 0; scale < 6; ++scale) {
        HIP(hipEventRecord(ev0));
        hipLaunchKernelGGL(op.fn, dim3(grid), dim3(block), 0, 0, iters, sink, ticks);
        HIP(hipEventRecord(ev1));
        HIP(hipGetLastError());
        HIP(hipEventSynchronize(ev1));
        HIP(hipEventElapsedTime(&trial_ms, ev0, ev1));
        if (trial_ms >= 40.f || iters >= 2000000u) break;
        double factor = trial_ms > 0.05f ? target_ms / double(trial_ms) : 50.0;
        if (factor < 2.0) factor = 2.0;
        if (factor > 50.0) factor = 50.0;
        uint64_t next = uint64_t(double(iters) * factor);
        if (next > 2000000ull) next = 2000000ull;
        if (next <= iters) next = iters * 2;
        iters = uint32_t(next);
    }
    double best = 1e9;
    for (int r = 0; r < 3; ++r) {
        HIP(hipEventRecord(ev0));
        hipLaunchKernelGGL(op.fn, dim3(grid), dim3(block), 0, 0, iters, sink, ticks);
        HIP(hipEventRecord(ev1));
        HIP(hipGetLastError());
        HIP(hipEventSynchronize(ev1));
        float ms = 0;
        HIP(hipEventElapsedTime(&ms, ev0, ev1));
        if (ms > 0.f && ms < best) best = ms;
    }
    double wave_insts = double(grid) * double(waves_per_block) * double(iters) * double(op.inst_per_iter);
    double total_ops = wave_insts * op.ops_per_inst;
    double tops = best > 0 ? total_ops / (best * 1e-3) / 1e12 : 0;
    std::printf(
        "RESULT {\"op\":\"%s\",\"isa\":\"%s\",\"grid\":%u,\"block\":%u,\"iters\":%u,"
        "\"ms\":%.3f,\"inst_per_iter\":%u,\"ops_per_inst\":%.1f,"
        "\"single_wave_cycles_per_inst\":%.3f,\"measured\":%.4f",
        op.name, op.isa, grid, block, iters, best, op.inst_per_iter, op.ops_per_inst, cyc_per_inst, tops);
    if (op.acc32) std::printf(",\"acc_reuse_cycles\":%.4f", op.acc_cycles);
    std::puts("}");
    std::fflush(stdout);
    HIP(hipEventDestroy(ev0));
    HIP(hipEventDestroy(ev1));
    HIP(hipFree(sink));
    HIP(hipFree(ticks));
    return 0;
}

int main() {
    if (int rc = pick_gfx1100()) return rc;
    hipDeviceProp_t p{};
    int cur = 0;
    HIP(hipGetDevice(&cur));
    HIP(hipGetDeviceProperties(&p, cur));
    uint32_t block = 256;
    uint32_t waves = block / uint32_t(p.warpSize);
    uint32_t grid = uint32_t(p.multiProcessorCount) * 8u;
    Op ops[] = {
        {"fp32_fma", "v_fma_f32", k_fp32, 16, 64.0,
         k_acc_reuse<AccOp::Fma, 32>, k_acc_reuse<AccOp::Fma, 96>},
        {"fp32_dual", "v_dual_fmac_f32", k_dual, 8, 128.0},
        {"fp16_pk", "v_pk_fma_f16", k_fp16, 16, 128.0},
        {"int8_dot4", "v_dot4_i32_iu8", k_i8, 16, 256.0},
        {"wmma_f16", "v_wmma_f32_16x16x16_f16", k_wmma_f16, 8, 8192.0,
         k_acc_reuse<AccOp::F16, 32>, k_acc_reuse<AccOp::F16, 96>},
        {"wmma_bf16", "v_wmma_f32_16x16x16_bf16", k_wmma_bf16, 8, 8192.0,
         k_acc_reuse<AccOp::BF16, 32>, k_acc_reuse<AccOp::BF16, 96>},
        {"wmma_i8", "v_wmma_i32_16x16x16_iu8", k_wmma_i8, 8, 8192.0,
         k_acc_reuse<AccOp::I8, 32>, k_acc_reuse<AccOp::I8, 96>},
    };
    // Run the isolated single-wave RAW chains together before loading the
    // whole chip for throughput measurements.
    uint32_t* ticks;
    HIP(hipMalloc(&ticks, sizeof(*ticks)));
    for (Op& op : ops) {
        if (op.acc32 && measure_acc_reuse(op.acc32, op.acc96, ticks, op.acc_cycles)) return 2;
    }
    HIP(hipFree(ticks));
    for (const Op& op : ops) {
        if (int rc = bench_one(op, grid, block, waves, 150.0)) return rc;
    }
    return 0;
}
