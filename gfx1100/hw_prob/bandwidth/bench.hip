// gfx1100 device-memory bandwidth. One JSON object per line.
// Does not time host-device copies.
#include <hip/hip_runtime.h>

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <vector>

#define HIP(x)                                                                 \
    do {                                                                       \
        hipError_t _e = (x);                                                   \
        if (_e != hipSuccess) {                                                \
            std::fprintf(stderr, "%s: %s\n", #x, hipGetErrorString(_e));       \
            std::exit(2);                                                      \
        }                                                                      \
    } while (0)

using u32x2 = uint32_t __attribute__((ext_vector_type(2)));
using u32x4 = uint32_t __attribute__((ext_vector_type(4)));
constexpr int kRead = 0;
constexpr int kWrite = 1;
constexpr int kCopy = 2;

template <int OP, int WIDTH>
__global__ void k_stream(const uint8_t* __restrict__ src, uint8_t* __restrict__ dst, size_t bytes,
                         uint32_t stride, uint32_t align, uint32_t reps, uint32_t* sink) {
    size_t tid = static_cast<size_t>(blockIdx.x) * blockDim.x + threadIdx.x;
    size_t step = static_cast<size_t>(gridDim.x) * blockDim.x;
    uint32_t acc = 0;
    size_t begin = (static_cast<size_t>(align) + WIDTH - 1) / WIDTH * WIDTH;
    if (begin >= bytes) return;
    for (uint32_t rep = 0; rep < reps; ++rep) {
    for (size_t elem = tid; begin + elem * stride + WIDTH <= bytes; elem += step) {
        size_t off = begin + elem * stride;
        const uint8_t* sp = src + off;
        uint8_t* dp = dst + off;
        if constexpr (OP == kRead) {
            if constexpr (WIDTH == 4) acc += *reinterpret_cast<const uint32_t*>(sp);
            else if constexpr (WIDTH == 8) acc += reinterpret_cast<const uint2*>(sp)->x;
            else acc += reinterpret_cast<const uint4*>(sp)->x;
        } else if constexpr (OP == kWrite) {
            if constexpr (WIDTH == 4) *reinterpret_cast<uint32_t*>(dp) = static_cast<uint32_t>(tid);
            else if constexpr (WIDTH == 8) *reinterpret_cast<uint2*>(dp) = uint2{static_cast<uint32_t>(tid), 1u};
            else *reinterpret_cast<uint4*>(dp) = uint4{static_cast<uint32_t>(tid), 1u, 2u, 3u};
        } else {
            if constexpr (WIDTH == 4) {
                uint32_t v = *reinterpret_cast<const uint32_t*>(sp);
                *reinterpret_cast<uint32_t*>(dp) = v;
                acc += v;
            } else if constexpr (WIDTH == 8) {
                uint2 v = *reinterpret_cast<const uint2*>(sp);
                *reinterpret_cast<uint2*>(dp) = v;
                acc += v.x;
            } else {
                uint4 v = *reinterpret_cast<const uint4*>(sp);
                *reinterpret_cast<uint4*>(dp) = v;
                acc += v.x;
            }
        }
    }
    }
    asm volatile("s_waitcnt vmcnt(0)" ::: "memory");
    if (threadIdx.x == 0) sink[blockIdx.x & 63u] = acc;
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
        return i;
    }
    std::fprintf(stderr, "no gfx1100\n");
    std::exit(2);
}

struct Case {
    const char* group;
    const char* op;
    int width;
    uint32_t threads;
    uint32_t stride;
    uint32_t align;
    size_t bytes;
};

template <typename Fn>
static double time_kernel(Fn launch, int reps) {
    hipEvent_t a, b;
    HIP(hipEventCreate(&a));
    HIP(hipEventCreate(&b));
    launch();
    HIP(hipDeviceSynchronize());
    double best = 1e100;
    for (int i = 0; i < reps; ++i) {
        HIP(hipEventRecord(a));
        launch();
        HIP(hipEventRecord(b));
        HIP(hipEventSynchronize(b));
        float ms = 0;
        HIP(hipEventElapsedTime(&ms, a, b));
        if (ms > 0.f && ms < best) best = ms;
    }
    HIP(hipEventDestroy(a));
    HIP(hipEventDestroy(b));
    return best;
}

template <int OP, int WIDTH>
static void launch_one(const uint8_t* src, uint8_t* dst, const Case& c, uint32_t grid, uint32_t reps, uint32_t* sink) {
    hipLaunchKernelGGL((k_stream<OP, WIDTH>), dim3(grid), dim3(c.threads), 0, 0, src, dst, c.bytes, c.stride,
                       c.align, reps, sink);
}

static void run_case(const Case& c, uint8_t* src, uint8_t* dst, int mp, uint32_t* sink) {
    uint32_t waves = uint32_t(mp) * 32u;
    uint32_t grid = waves / std::max(c.threads / 32u, 1u);
    size_t moved = c.bytes;
    if (c.stride > static_cast<uint32_t>(c.width)) moved = c.bytes / c.stride * static_cast<size_t>(c.width);
    uint32_t reps = 1;
    while (static_cast<unsigned long long>(reps) * moved < (256ull << 20) && reps < 256u) ++reps;
    auto go = [&]() {
        if (c.op[0] == 'r' && c.width == 4) launch_one<kRead, 4>(src, dst, c, grid, reps, sink);
        else if (c.op[0] == 'r' && c.width == 8) launch_one<kRead, 8>(src, dst, c, grid, reps, sink);
        else if (c.op[0] == 'r') launch_one<kRead, 16>(src, dst, c, grid, reps, sink);
        else if (c.op[0] == 'w' && c.width == 4) launch_one<kWrite, 4>(src, dst, c, grid, reps, sink);
        else if (c.op[0] == 'w' && c.width == 8) launch_one<kWrite, 8>(src, dst, c, grid, reps, sink);
        else if (c.op[0] == 'w') launch_one<kWrite, 16>(src, dst, c, grid, reps, sink);
        else if (c.width == 4) launch_one<kCopy, 4>(src, dst, c, grid, reps, sink);
        else if (c.width == 8) launch_one<kCopy, 8>(src, dst, c, grid, reps, sink);
        else launch_one<kCopy, 16>(src, dst, c, grid, reps, sink);
    };
    double ms = time_kernel([&]() { go(); }, 3);
    HIP(hipGetLastError());
    double traffic = ((c.op[0] == 'c') ? 2.0 * double(moved) : double(moved)) * reps;
    double gbps = traffic / (ms * 1e-3) / 1e9;
    std::printf(
        "ROW {\"group\":\"%s\",\"op\":\"%s\",\"engine\":\"kernel\",\"width\":%d,\"threads\":%u,"
        "\"stride\":%u,\"align\":%u,\"bytes\":%zu,\"ms\":%.3f,\"gbps\":%.2f}\n",
        c.group, c.op, c.width, c.threads, c.stride, c.align, c.bytes, ms, gbps);
    std::fflush(stdout);
}

static void run_dma(const char* op, size_t bytes, uint8_t* src, uint8_t* dst) {
    hipEvent_t a, b;
    HIP(hipEventCreate(&a));
    HIP(hipEventCreate(&b));
    uint32_t reps = 1;
    while (static_cast<unsigned long long>(reps) * bytes < (256ull << 20) && reps < 64u) ++reps;
    auto once = [&]() {
        for (uint32_t i = 0; i < reps; ++i) {
            if (op[0] == 'c' || op[0] == 'r') HIP(hipMemcpy(dst, src, bytes, hipMemcpyDeviceToDevice));
            else HIP(hipMemset(dst, 1, bytes));
        }
    };
    once();
    double best = 1e100;
    for (int i = 0; i < 3; ++i) {
        HIP(hipEventRecord(a));
        once();
        HIP(hipEventRecord(b));
        HIP(hipEventSynchronize(b));
        float ms = 0;
        HIP(hipEventElapsedTime(&ms, a, b));
        if (ms > 0.f && ms < best) best = ms;
    }
    double traffic = (op[0] == 'c' ? 2.0 * double(bytes) : double(bytes)) * reps;
    std::printf(
        "ROW {\"group\":\"dma\",\"op\":\"%s\",\"engine\":\"sdma\",\"width\":0,\"threads\":0,"
        "\"stride\":0,\"align\":0,\"bytes\":%zu,\"ms\":%.3f,\"gbps\":%.2f}\n",
        op, bytes, best, traffic / (best * 1e-3) / 1e9);
    std::fflush(stdout);
}

int main() {
    int dev = pick();
    hipDeviceProp_t p{};
    HIP(hipGetDeviceProperties(&p, dev));
    size_t free_b = 0, total_b = 0;
    HIP(hipMemGetInfo(&free_b, &total_b));
    size_t cap = (free_b / 4) & ~size_t(0xFFFFF);
    if (cap > (size_t(1024) << 20)) cap = size_t(1024) << 20;
    uint8_t *src = nullptr, *dst = nullptr;
    HIP(hipMalloc(&src, cap));
    HIP(hipMalloc(&dst, cap));
    HIP(hipMemset(src, 1, cap));
    uint32_t* sink = nullptr;
    HIP(hipMalloc(&sink, 256));
    std::printf("ALLOC {\"bytes\":%zu,\"free\":%zu,\"total\":%zu}\n", cap, free_b, total_b);

    const size_t sizes[] = {size_t(1) << 20, size_t(4) << 20, size_t(16) << 20, size_t(64) << 20,
                            size_t(256) << 20, cap};
    for (size_t bytes : sizes) {
        if (bytes > cap || bytes < (16u << 10)) continue;
        const char* group = bytes <= (4ull << 20) ? "gl2" : bytes <= (64ull << 20) ? "infinity" : "dram";
        for (const char* op : {"read", "write", "copy"}) {
            run_case({group, op, 16, 256, 16, 0, bytes}, src, dst, p.multiProcessorCount, sink);
        }
    }
    for (int width : {4, 8, 16}) {
        run_case({"width", "read", width, 256, uint32_t(width), 0, size_t(256) << 20}, src, dst,
                 p.multiProcessorCount, sink);
        run_case({"width", "write", width, 256, uint32_t(width), 0, size_t(256) << 20}, src, dst,
                 p.multiProcessorCount, sink);
    }
    for (uint32_t threads : {32u, 64u, 128u, 256u, 512u}) {
        run_case({"granularity", "read", 16, threads, 16, 0, size_t(256) << 20}, src, dst, p.multiProcessorCount,
                 sink);
    }
    for (uint32_t stride : {16u, 32u, 64u, 128u, 256u, 512u}) {
        run_case({"stride", "read", 16, 256, stride, 0, size_t(256) << 20}, src, dst, p.multiProcessorCount, sink);
    }
    for (uint32_t align : {0u, 16u, 64u, 128u, 256u, 4096u}) {
        run_case({"align", "read", 16, 256, 16, align, size_t(256) << 20}, src, dst, p.multiProcessorCount, sink);
    }
    for (size_t bytes : {size_t(16) << 20, size_t(256) << 20, cap}) {
        run_dma("copy", bytes, src, dst);
        run_dma("write", bytes, src, dst);
    }
    return 0;
}
