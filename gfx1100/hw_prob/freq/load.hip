#include <hip/hip_runtime.h>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
__global__ void k_fma(uint32_t iters, float* sink) {
    float a = 1.0001f, b = 0.9997f;
    float r0=a,r1=a,r2=a,r3=a,r4=a,r5=a,r6=a,r7=a;
    for (uint32_t i = 0; i < iters; ++i) {
        asm volatile(
            "v_fma_f32 %0, %8, %9, %0\n v_fma_f32 %1, %8, %9, %1\n"
            "v_fma_f32 %2, %8, %9, %2\n v_fma_f32 %3, %8, %9, %3\n"
            "v_fma_f32 %4, %8, %9, %4\n v_fma_f32 %5, %8, %9, %5\n"
            "v_fma_f32 %6, %8, %9, %6\n v_fma_f32 %7, %8, %9, %7\n"
            : "+v"(r0),"+v"(r1),"+v"(r2),"+v"(r3),"+v"(r4),"+v"(r5),"+v"(r6),"+v"(r7)
            : "v"(a), "v"(b));
    }
    if (threadIdx.x == 0) sink[blockIdx.x & 63] = r0 + r7;
}
__global__ void k_read(const uint8_t* src, size_t n, uint32_t reps, uint32_t* sink) {
    size_t tid = size_t(blockIdx.x) * blockDim.x + threadIdx.x;
    size_t step = size_t(gridDim.x) * blockDim.x;
    uint32_t acc = 0;
    for (uint32_t r = 0; r < reps; ++r) {
        for (size_t i = tid; i < n; i += step) acc += src[i * 16];
    }
    if (threadIdx.x == 0) sink[blockIdx.x & 63] = acc;
}
static int gfx() {
    int n = 0;
    if (hipGetDeviceCount(&n) != hipSuccess) return -1;
    for (int i = 0; i < n; ++i) {
        hipDeviceProp_t p{};
        if (hipGetDeviceProperties(&p, i) != hipSuccess) return -1;
        if (std::strncmp(p.gcnArchName, "gfx1100", 7) == 0) {
            hipSetDevice(i);
            return i;
        }
    }
    return -1;
}
int main(int argc, char** argv) {
    if (argc < 2) return 2;
    int dev = gfx();
    if (dev < 0) return 2;
    hipDeviceProp_t p{};
    hipGetDeviceProperties(&p, dev);
    std::string mode = argv[1];
    float* sink = nullptr;
    hipMalloc(&sink, 256);
    hipEvent_t a, b;
    hipEventCreate(&a);
    hipEventCreate(&b);
    if (mode == "fma") {
        uint32_t blocks = argc > 2 ? std::strtoul(argv[2], nullptr, 10) : uint32_t(p.multiProcessorCount) * 8u;
        hipEventRecord(a);
        k_fma<<<blocks, 256>>>(4000u, sink);
        hipEventRecord(b);
        hipEventSynchronize(b);
        float ms = 1.f;
        hipEventElapsedTime(&ms, a, b);
        uint32_t iters = ms > 0.05f ? uint32_t(4000.0 * (2500.0 / ms)) : 200000u;
        if (iters < 4000u) iters = 4000u;
        std::printf("LOAD {\"mode\":\"fma\",\"blocks\":%u,\"iters\":%u}\n", blocks, iters);
        std::fflush(stdout);
        k_fma<<<blocks, 256>>>(iters, sink);
    } else if (mode == "read") {
        size_t bytes = 256ull << 20;
        uint8_t* buf = nullptr;
        hipMalloc(&buf, bytes);
        hipMemset(buf, 1, bytes);
        uint32_t grid = uint32_t(p.multiProcessorCount) * 4u;
        hipEventRecord(a);
        k_read<<<grid, 256>>>(buf, bytes / 16, 1u, reinterpret_cast<uint32_t*>(sink));
        hipEventRecord(b);
        hipEventSynchronize(b);
        float ms = 1.f;
        hipEventElapsedTime(&ms, a, b);
        uint32_t reps = ms > 0.05f ? uint32_t(2500.0 / ms) : 8u;
        if (reps < 1u) reps = 1u;
        std::printf("LOAD {\"mode\":\"read\",\"bytes\":%zu,\"reps\":%u}\n", bytes, reps);
        std::fflush(stdout);
        k_read<<<grid, 256>>>(buf, bytes / 16, reps, reinterpret_cast<uint32_t*>(sink));
    } else {
        return 2;
    }
    if (hipDeviceSynchronize() != hipSuccess) return 2;
    std::printf("DONE\n");
    return 0;
}
