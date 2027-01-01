#include <hip/hip_runtime.h>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <vector>
#define HIP(x) do { hipError_t _e = (x); if (_e != hipSuccess) { \
  std::fprintf(stderr, "%s: %s\n", #x, hipGetErrorString(_e)); std::exit(2); } } while (0)
__device__ __forceinline__ uint32_t shader_cycles() {
    uint32_t v = 0;
    asm volatile("s_getreg_b32 %0, hwreg(HW_REG_SHADER_CYCLES)" : "=s"(v));
    return v;
}
__device__ __forceinline__ uint64_t sload(uint64_t ptr) {
    uint32_t lo = static_cast<uint32_t>(ptr);
    uint32_t hi = static_cast<uint32_t>(ptr >> 32);
    uint32_t olo = 0, ohi = 0;
    asm volatile(
        "v_readfirstlane_b32 s4, %2\n"
        "v_readfirstlane_b32 s5, %3\n"
        "s_load_b64 s[6:7], s[4:5], 0x0\n"
        "s_waitcnt lgkmcnt(0)\n"
        "v_mov_b32 %0, s6\n"
        "v_mov_b32 %1, s7\n"
        : "=v"(olo), "=v"(ohi)
        : "v"(lo), "v"(hi)
        : "s4", "s5", "s6", "s7", "memory");
    return static_cast<uint64_t>(olo) | (static_cast<uint64_t>(ohi) << 32);
}
__global__ void k_chase(uint64_t start, uint32_t warm, uint32_t steps, uint32_t* ticks, uint32_t* sink) {
    if (threadIdx.x != 0) return;
    uint64_t ptr = start;
    for (uint32_t i = 0; i < warm; ++i) ptr = sload(ptr);
    uint32_t t0 = shader_cycles();
    for (uint32_t i = 0; i < steps; ++i) ptr = sload(ptr);
    ticks[0] = (shader_cycles() - t0) & 0xFFFFFu;
    sink[0] = static_cast<uint32_t>(ptr);
}
__global__ void k_waves(uint64_t base, uint32_t stride, uint32_t warm, uint32_t steps, uint32_t* ticks, uint32_t* sink) {
    uint32_t wave = threadIdx.x >> 5;
    if ((threadIdx.x & 31u) != 0) return;
    uint64_t ptr = base + uint64_t(wave) * stride;
    for (uint32_t i = 0; i < warm; ++i) ptr = sload(ptr);
    uint32_t t0 = shader_cycles();
    for (uint32_t i = 0; i < steps; ++i) ptr = sload(ptr);
    ticks[wave] = (shader_cycles() - t0) & 0xFFFFFu;
    sink[wave] = static_cast<uint32_t>(ptr);
}
__global__ void k_line(const uint8_t* base, uint32_t delta, uint32_t reps, uint32_t* ticks, uint32_t* sink) {
    if (threadIdx.x != 0) return;
    uint32_t total = 0, acc = 0;
    for (uint32_t r = 0; r < reps; ++r) {
        uint64_t p0 = reinterpret_cast<uint64_t>(base + static_cast<size_t>(r) * 4096u);
        uint64_t p1 = p0 + delta;
        uint64_t v0 = 0, v1 = 0;
        asm volatile("s_dcache_inv\n s_waitcnt lgkmcnt(0)" ::: "memory");
        v0 = sload(p0);
        p1 += v0 & 0ull;
        uint32_t t0 = shader_cycles();
        v1 = sload(p1);
        total += (shader_cycles() - t0) & 0xFFFFFu;
        acc += static_cast<uint32_t>(v0 + v1);
    }
    ticks[0] = total;
    sink[0] = acc;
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
int main() {
    int nd = 0;
    HIP(hipGetDeviceCount(&nd));
    int picked = -1;
    for (int i = 0; i < nd; ++i) {
        hipDeviceProp_t p{};
        HIP(hipGetDeviceProperties(&p, i));
        if (std::strncmp(p.gcnArchName, "gfx1100", 7) != 0) continue;
        HIP(hipSetDevice(i));
        picked = i;
        std::printf("DEVICE {\"index\":%d,\"name\":\"%s\",\"arch\":\"%s\",\"mp\":%d,\"warp\":%d}\n",
                    i, p.name, p.gcnArchName, p.multiProcessorCount, p.warpSize);
        break;
    }
    if (picked < 0) return 2;
    constexpr size_t kBytes = 256u << 10;
    uint8_t* d_buf = nullptr;
    HIP(hipMalloc(&d_buf, kBytes));
    std::vector<uint8_t> host(kBytes);
    uint32_t *d_ticks = nullptr, *d_sink = nullptr;
    HIP(hipMalloc(&d_ticks, 64));
    HIP(hipMalloc(&d_sink, 64));
    uint64_t dev = reinterpret_cast<uint64_t>(d_buf);
    for (uint32_t delta : {0u, 16u, 32u, 48u, 64u, 80u, 128u, 256u}) {
        constexpr uint32_t kReps = 32;
        hipLaunchKernelGGL(k_line, dim3(1), dim3(32), 0, 0, d_buf, delta, kReps, d_ticks, d_sink);
        HIP(hipGetLastError());
        HIP(hipDeviceSynchronize());
        uint32_t total = 0;
        HIP(hipMemcpy(&total, d_ticks, 4, hipMemcpyDeviceToHost));
        std::printf("LINE {\"delta\":%u,\"cycles\":%.2f}\n", delta, double(total) / kReps);
        std::fflush(stdout);
    }
    const uint32_t steps = 32;
    for (uint32_t kb : {4u, 8u, 12u, 16u, 20u, 24u, 32u, 48u, 64u}) {
        size_t bytes = size_t(kb) << 10;
        int count = int(bytes / 64u);
        fill_chain(host.data(), dev, 64, count);
        HIP(hipMemcpy(d_buf, host.data(), bytes, hipMemcpyHostToDevice));
        hipLaunchKernelGGL(k_chase, dim3(1), dim3(32), 0, 0, dev, uint32_t(count), steps, d_ticks, d_sink);
        HIP(hipGetLastError());
        HIP(hipDeviceSynchronize());
        uint32_t ticks = 0;
        HIP(hipMemcpy(&ticks, d_ticks, 4, hipMemcpyDeviceToHost));
        std::printf("WS {\"kb\":%u,\"cycles\":%.2f}\n", kb, double(ticks) / steps);
        std::fflush(stdout);
    }
    constexpr uint32_t kRegion = 12u << 10;
    int count = int(kRegion / 64u);
    for (int waves : {1, 2, 4}) {
        for (int w = 0; w < waves; ++w)
            fill_chain(host.data() + size_t(w) * kRegion, dev + uint64_t(w) * kRegion, 64, count);
        HIP(hipMemcpy(d_buf, host.data(), size_t(waves) * kRegion, hipMemcpyHostToDevice));
        hipLaunchKernelGGL(k_waves, dim3(1), dim3(waves * 32), 0, 0, dev, kRegion, uint32_t(count), steps, d_ticks, d_sink);
        HIP(hipGetLastError());
        HIP(hipDeviceSynchronize());
        std::vector<uint32_t> ticks(waves);
        HIP(hipMemcpy(ticks.data(), d_ticks, waves * 4, hipMemcpyDeviceToHost));
        double sum = 0;
        for (uint32_t cyc : ticks) sum += double(cyc) / steps;
        std::printf("SHARE {\"waves\":%d,\"region_kb\":12,\"cycles\":%.2f}\n", waves, sum / waves);
        std::fflush(stdout);
    }
    return 0;
}
