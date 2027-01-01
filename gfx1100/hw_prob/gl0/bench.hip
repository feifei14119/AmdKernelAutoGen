// gfx1100 GL0 and uTCL0 probe. One JSON object per line.
#include <hip/hip_runtime.h>

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <vector>

#define HIP(x)                                                                 \
    do {                                                                       \
        hipError_t _e = (x);                                                   \
        if (_e != hipSuccess) {                                                \
            std::fprintf(stderr, "%s: %s\n", #x, hipGetErrorString(_e));       \
            std::exit(2);                                                      \
        }                                                                      \
    } while (0)

__device__ __forceinline__ uint32_t shader_cycles() {
    uint32_t v = 0;
    asm volatile("s_getreg_b32 %0, hwreg(HW_REG_SHADER_CYCLES)" : "=s"(v));
    return v;
}

__device__ __forceinline__ uint64_t load64(uint64_t ptr) {
    uint64_t nxt = 0;
    asm volatile("global_load_b64 %0, %1, off\n s_waitcnt vmcnt(0)" : "=v"(nxt) : "v"(ptr) : "memory");
    return nxt;
}

__global__ void k_chase(uint64_t start, uint32_t warm, uint32_t steps, uint32_t* ticks, uint32_t* sink) {
    if (threadIdx.x != 0) return;
    uint64_t ptr = start;
    for (uint32_t i = 0; i < warm; ++i) ptr = load64(ptr);
    uint32_t t0 = shader_cycles();
    for (uint32_t i = 0; i < steps; ++i) ptr = load64(ptr);
    ticks[blockIdx.x] = (shader_cycles() - t0) & 0xFFFFFu;
    sink[blockIdx.x & 63u] = static_cast<uint32_t>(ptr);
}

__global__ void k_line(const uint8_t* base, uint32_t delta, uint32_t reps, uint32_t* ticks, uint32_t* sink) {
    if (threadIdx.x != 0) return;
    uint32_t acc = 0;
    uint32_t total = 0;
    for (uint32_t r = 0; r < reps; ++r) {
        uint64_t p0 = reinterpret_cast<uint64_t>(base + static_cast<size_t>(r) * 4096u);
        uint64_t p1 = p0 + delta;
        uint32_t v0 = 0, v1 = 0;
        asm volatile("buffer_gl0_inv\n s_waitcnt lgkmcnt(0)\n s_waitcnt vmcnt(0)" ::: "memory");
        asm volatile("global_load_b32 %0, %1, off\n s_waitcnt vmcnt(0)" : "=v"(v0) : "v"(p0) : "memory");
        p1 += static_cast<uint64_t>(v0 & 0u);
        uint32_t t0 = shader_cycles();
        asm volatile("global_load_b32 %0, %1, off\n s_waitcnt vmcnt(0)" : "=v"(v1) : "v"(p1) : "memory");
        total += (shader_cycles() - t0) & 0xFFFFFu;
        acc += v0 + v1;
    }
    ticks[0] = total;
    sink[0] = acc;
}


__global__ void k_waves(uint64_t base, uint32_t stride, uint32_t warm, uint32_t steps, uint32_t* ticks, uint32_t* sink) {
    uint32_t wave = threadIdx.x >> 5;
    if ((threadIdx.x & 31u) != 0) return;
    uint64_t ptr = base + uint64_t(wave) * stride;
    for (uint32_t i = 0; i < warm; ++i) ptr = load64(ptr);
    uint32_t t0 = shader_cycles();
    for (uint32_t i = 0; i < steps; ++i) ptr = load64(ptr);
    ticks[wave] = (shader_cycles() - t0) & 0xFFFFFu;
    sink[wave] = static_cast<uint32_t>(ptr);
}

__global__ void k_hit_bw(const uint8_t* base, uint32_t iters, uint32_t* sink) {
    uint64_t ptr = reinterpret_cast<uint64_t>(base + (static_cast<size_t>(threadIdx.x & 31u) << 7));
    uint64_t r0 = 0, r1 = 0, r2 = 0, r3 = 0, r4 = 0, r5 = 0, r6 = 0, r7 = 0;
    for (uint32_t n = 0; n < iters; ++n) {
        asm volatile(
            "global_load_b64 %0, %8, off\n global_load_b64 %1, %8, off\n"
            "global_load_b64 %2, %8, off\n global_load_b64 %3, %8, off\n"
            "global_load_b64 %4, %8, off\n global_load_b64 %5, %8, off\n"
            "global_load_b64 %6, %8, off\n global_load_b64 %7, %8, off\n"
            : "+v"(r0), "+v"(r1), "+v"(r2), "+v"(r3), "+v"(r4), "+v"(r5), "+v"(r6), "+v"(r7)
            : "v"(ptr)
            : "memory");
    }
    asm volatile("s_waitcnt vmcnt(0)" ::: "memory");
    if (threadIdx.x == 0) sink[blockIdx.x & 63u] = static_cast<uint32_t>(r0 + r7);
}

static void fill_chain(uint8_t* host, uint64_t dev, size_t stride, int n) {
    std::vector<int> order(n);
    for (int i = 0; i < n; ++i) order[i] = i;
    std::mt19937 rng(1);
    for (int i = n - 1; i > 0; --i) {
        std::uniform_int_distribution<int> dist(0, i);
        std::swap(order[i], order[dist(rng)]);
    }
    for (int i = 0; i < n; ++i) {
        uint64_t next = dev + static_cast<uint64_t>(order[(i + 1) % n]) * stride;
        std::memcpy(host + static_cast<size_t>(order[i]) * stride, &next, 8);
    }
}

static uint32_t chase(uint64_t start, uint32_t warm, uint32_t steps, uint32_t* d_ticks, uint32_t* d_sink) {
    hipLaunchKernelGGL(k_chase, dim3(1), dim3(32), 0, 0, start, warm, steps, d_ticks, d_sink);
    HIP(hipGetLastError());
    HIP(hipDeviceSynchronize());
    uint32_t ticks = 0;
    HIP(hipMemcpy(&ticks, d_ticks, 4, hipMemcpyDeviceToHost));
    return ticks;
}

int main() {
    int n = 0;
    HIP(hipGetDeviceCount(&n));
    int picked = -1;
    for (int i = 0; i < n; ++i) {
        hipDeviceProp_t p{};
        HIP(hipGetDeviceProperties(&p, i));
        if (std::strncmp(p.gcnArchName, "gfx1100", 7) == 0) {
            picked = i;
            HIP(hipSetDevice(i));
            std::fflush(stdout);
            std::printf("DEVICE {\"index\":%d,\"name\":\"%s\",\"arch\":\"%s\",\"mp\":%d,\"warp\":%d}\n",
                        i, p.name, p.gcnArchName, p.multiProcessorCount, p.warpSize);
            std::fflush(stdout);
            break;
        }
    }
    if (picked < 0) {
        std::fprintf(stderr, "no gfx1100\n");
        return 2;
    }

    constexpr size_t kBytes = 8u << 20;
    uint8_t* d_buf = nullptr;
    HIP(hipMalloc(&d_buf, kBytes));
    std::vector<uint8_t> host(kBytes, 0);
    uint32_t *d_ticks = nullptr, *d_sink = nullptr;
    HIP(hipMalloc(&d_ticks, 4096 * 4));
    HIP(hipMalloc(&d_sink, 4096 * 8));
    uint64_t dev = reinterpret_cast<uint64_t>(d_buf);

    for (uint32_t delta : {0u, 16u, 32u, 64u, 96u, 128u, 160u, 192u, 256u, 512u}) {
        constexpr uint32_t kReps = 32;
        hipLaunchKernelGGL(k_line, dim3(1), dim3(32), 0, 0, d_buf, delta, kReps, d_ticks, d_sink);
        HIP(hipGetLastError());
        HIP(hipDeviceSynchronize());
        uint32_t total = 0;
        HIP(hipMemcpy(&total, d_ticks, 4, hipMemcpyDeviceToHost));
        std::printf("LINE {\"delta\":%u,\"cycles\":%.2f}\n", delta, double(total) / kReps);
    }

    const uint32_t steps = 48;
    for (uint32_t kb : {4u, 8u, 16u, 24u, 32u, 40u, 48u, 64u, 96u, 128u, 256u, 512u, 1024u, 2048u}) {
        size_t bytes = size_t(kb) << 10;
        int count = int(bytes / 128u);
        fill_chain(host.data(), dev, 128, count);
        if (bytes > kBytes) break;
        if (bytes > kBytes) break;
        HIP(hipMemcpy(d_buf, host.data(), bytes, hipMemcpyHostToDevice));
        uint32_t ticks = chase(dev, uint32_t(count), steps, d_ticks, d_sink);
        std::printf("WS {\"kb\":%u,\"cycles\":%.2f}\n", kb, double(ticks) / steps);
        std::fflush(stdout);
    }

    for (uint32_t pages : {4u, 8u, 16u, 32u, 48u, 64u, 96u, 128u, 192u, 256u, 384u, 512u, 768u, 1024u, 1536u, 2048u}) {
        size_t bytes = size_t(pages) * 4096u;
        fill_chain(host.data(), dev, 4096, int(pages));
        if (bytes > kBytes) break;
        HIP(hipMemcpy(d_buf, host.data(), bytes, hipMemcpyHostToDevice));
        uint32_t ticks = chase(dev, pages, steps, d_ticks, d_sink);
        std::printf("TLB {\"pages\":%u,\"cycles\":%.2f}\n", pages, double(ticks) / steps);
        std::fflush(stdout);
    }

    constexpr uint32_t kRegion = 24u << 10;
    int count = int(kRegion / 128u);
    for (int waves : {1, 2, 4, 8}) {
        size_t bytes = size_t(waves) * kRegion;
        for (int w = 0; w < waves; ++w) {
            fill_chain(host.data() + size_t(w) * kRegion, dev + uint64_t(w) * kRegion, 128, count);
        }
        HIP(hipMemcpy(d_buf, host.data(), bytes, hipMemcpyHostToDevice));
        hipLaunchKernelGGL(k_waves, dim3(1), dim3(waves * 32), 0, 0, dev, kRegion, uint32_t(count), steps, d_ticks, d_sink);
        HIP(hipGetLastError());
        HIP(hipDeviceSynchronize());
        std::vector<uint32_t> ticks(waves);
        HIP(hipMemcpy(ticks.data(), d_ticks, waves * 4, hipMemcpyDeviceToHost));
        double sum = 0;
        for (uint32_t cyc : ticks) sum += double(cyc) / steps;
        std::printf("SHARE {\"waves\":%d,\"region_kb\":24,\"cycles\":%.2f}\n", waves, sum / waves);
        std::fflush(stdout);
    }

    hipDeviceProp_t prop{};
    HIP(hipGetDeviceProperties(&prop, picked));
    uint32_t grid = uint32_t(prop.multiProcessorCount);
    uint32_t iters = 200000;
    hipLaunchKernelGGL(k_hit_bw, dim3(grid), dim3(256), 0, 0, d_buf, 1000u, d_sink);
    HIP(hipDeviceSynchronize());
    hipEvent_t e0, e1;
    HIP(hipEventCreate(&e0));
    HIP(hipEventCreate(&e1));
    double best = 1e9;
    for (int r = 0; r < 3; ++r) {
        HIP(hipEventRecord(e0));
        hipLaunchKernelGGL(k_hit_bw, dim3(grid), dim3(256), 0, 0, d_buf, iters, d_sink);
        HIP(hipEventRecord(e1));
        HIP(hipGetLastError());
        HIP(hipEventSynchronize(e1));
        float ms = 0;
        HIP(hipEventElapsedTime(&ms, e0, e1));
        if (ms > 0.f && ms < best) best = ms;
    }
    double bytes = double(grid) * 8.0 * double(iters) * 8.0 * 8.0;
    std::printf("BW {\"grid\":%u,\"block\":256,\"ms\":%.3f,\"gbps\":%.2f}\n", grid, best, bytes / (best * 1e-3) / 1e9);
    return 0;
}
