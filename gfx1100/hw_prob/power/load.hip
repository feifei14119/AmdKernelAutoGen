#include <hip/hip_runtime.h>
#include <cstdint>
#include <cstdio>
#include <cstring>
__global__ void k_fma(uint32_t iters, float* sink) {
    float a = 1.0001f, b = 0.9997f;
    float r0=a,r1=a,r2=a,r3=a,r4=a,r5=a,r6=a,r7=a;
    float r8=a,r9=a,r10=a,r11=a,r12=a,r13=a,r14=a,r15=a;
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
            : "+v"(r0),"+v"(r1),"+v"(r2),"+v"(r3),"+v"(r4),"+v"(r5),"+v"(r6),"+v"(r7),
              "+v"(r8),"+v"(r9),"+v"(r10),"+v"(r11),"+v"(r12),"+v"(r13),"+v"(r14),"+v"(r15)
            : "v"(a), "v"(b));
    }
    if (threadIdx.x == 0) sink[blockIdx.x & 63] = r0 + r15;
}
int main() {
    int n = 0;
    if (hipGetDeviceCount(&n) != hipSuccess) return 2;
    int dev = -1;
    for (int i = 0; i < n; ++i) {
        hipDeviceProp_t p{};
        if (hipGetDeviceProperties(&p, i) != hipSuccess) return 2;
        if (std::strncmp(p.gcnArchName, "gfx1100", 7) == 0) { dev = i; break; }
    }
    if (dev < 0) return 2;
    if (hipSetDevice(dev) != hipSuccess) return 2;
    hipDeviceProp_t p{};
    if (hipGetDeviceProperties(&p, dev) != hipSuccess) return 2;
    float* sink = nullptr;
    if (hipMalloc(&sink, 256) != hipSuccess) return 2;
    uint32_t grid = uint32_t(p.multiProcessorCount) * 8u;
    hipEvent_t a, b;
    hipEventCreate(&a); hipEventCreate(&b);
    hipEventRecord(a);
    k_fma<<<grid, 256>>>(20000u, sink);
    hipEventRecord(b);
    hipEventSynchronize(b);
    float ms = 1.f;
    hipEventElapsedTime(&ms, a, b);
    uint32_t iters = ms > 0.05f ? uint32_t(20000.0 * (3000.0 / ms)) : 200000u;
    if (iters < 20000u) iters = 20000u;
    if (iters > 5000000u) iters = 5000000u;
    std::printf("LOAD {\"iters\":%u,\"trial_ms\":%.2f}\n", iters, ms);
    std::fflush(stdout);
    k_fma<<<grid, 256>>>(iters, sink);
    if (hipDeviceSynchronize() != hipSuccess) return 2;
    std::printf("DONE\n");
    return 0;
}
