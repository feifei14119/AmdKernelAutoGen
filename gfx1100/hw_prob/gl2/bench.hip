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

template <int MODE>
__device__ __forceinline__ uint64_t load64(uint64_t ptr) {
    uint64_t nxt = 0;
    if constexpr (MODE == 1) {
        asm volatile("buffer_gl0_inv\n s_waitcnt lgkmcnt(0)\n global_load_b64 %0, %1, off\n s_waitcnt vmcnt(0)"
                     : "=v"(nxt) : "v"(ptr) : "memory");
    } else if constexpr (MODE == 2) {
        asm volatile("buffer_gl0_inv\n buffer_gl1_inv\n s_waitcnt lgkmcnt(0)\n global_load_b64 %0, %1, off\n s_waitcnt vmcnt(0)"
                     : "=v"(nxt) : "v"(ptr) : "memory");
    } else {
        asm volatile("global_load_b64 %0, %1, off\n s_waitcnt vmcnt(0)" : "=v"(nxt) : "v"(ptr) : "memory");
    }
    return nxt;
}
template <int MODE>
__global__ void k_chase(uint64_t start, uint32_t warm, uint32_t steps, uint32_t* ticks, uint32_t* sink) {
    if (threadIdx.x != 0) return;
    uint64_t ptr = start;
    for (uint32_t i = 0; i < warm; ++i) ptr = load64<MODE>(ptr);
    uint32_t t0 = shader_cycles();
    for (uint32_t i = 0; i < steps; ++i) ptr = load64<MODE>(ptr);
    ticks[0] = (shader_cycles() - t0) & 0xFFFFFu;
    sink[0] = static_cast<uint32_t>(ptr);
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
template <int MODE>
static void sweep(uint8_t* host, uint8_t* d_buf, uint64_t dev, uint32_t* d_ticks, uint32_t* d_sink,
                  const uint32_t* kb, int nkb, size_t stride, uint32_t steps, const char* tag) {
    for (int i = 0; i < nkb; ++i) {
        size_t bytes = size_t(kb[i]) << 10;
        int count = int(bytes / stride);
        fill_chain(host, dev, stride, count);
        HIP(hipMemcpy(d_buf, host, bytes, hipMemcpyHostToDevice));
        hipLaunchKernelGGL(k_chase<MODE>, dim3(1), dim3(32), 0, 0, dev, uint32_t(count), steps, d_ticks, d_sink);
        HIP(hipGetLastError());
        HIP(hipDeviceSynchronize());
        uint32_t ticks = 0;
        HIP(hipMemcpy(&ticks, d_ticks, 4, hipMemcpyDeviceToHost));
        std::printf("%s {\"kb\":%u,\"cycles\":%.2f}\n", tag, kb[i], double(ticks) / steps);
        std::fflush(stdout);
    }
}
static int pick() {
    int n = 0;
    HIP(hipGetDeviceCount(&n));
    for (int i = 0; i < n; ++i) {
        hipDeviceProp_t p{};
        HIP(hipGetDeviceProperties(&p, i));
        if (std::strncmp(p.gcnArchName, "gfx1100", 7) != 0) continue;
        HIP(hipSetDevice(i));
        std::printf("DEVICE {\"index\":%d,\"name\":\"%s\",\"arch\":\"%s\",\"mp\":%d,\"warp\":%d}\n",
                    i, p.name, p.gcnArchName, p.multiProcessorCount, p.warpSize);
        std::fflush(stdout);
        return 0;
    }
    std::fprintf(stderr, "no gfx1100\n");
    return 2;
}

int main() {
    if (int rc = pick()) return rc;
    constexpr size_t kBytes = 20ull << 20;
    uint8_t* d_buf = nullptr;
    HIP(hipMalloc(&d_buf, kBytes));
    std::vector<uint8_t> host(kBytes);
    uint32_t *d_ticks = nullptr, *d_sink = nullptr;
    HIP(hipMalloc(&d_ticks, 4));
    HIP(hipMalloc(&d_sink, 4));
    const uint32_t kb[] = {512u, 1024u, 2048u, 3072u, 4096u, 5120u, 6144u, 8192u, 10240u, 12288u, 16384u};
    sweep<2>(host.data(), d_buf, reinterpret_cast<uint64_t>(d_buf), d_ticks, d_sink,
                  kb, int(sizeof(kb) / sizeof(kb[0])), 128, 32u, "WS");
    return 0;
}
