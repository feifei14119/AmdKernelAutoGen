// gfx1100 LDS size, residency, bank conflict, and throughput.
// One tagged JSON sample per line.
#include <hip/hip_runtime.h>

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <cstdio>
#include <cstring>
#include <vector>

#define HIP(x)                                                                 \
    do {                                                                       \
        hipError_t _e = (x);                                                   \
        if (_e != hipSuccess) {                                                \
            std::fprintf(stderr, "%s: %s\n", #x, hipGetErrorString(_e));       \
            return 2;                                                          \
        }                                                                      \
    } while (0)

extern __shared__ __align__(16) uint32_t smem[];

__device__ __forceinline__ uint32_t shader_cycles() {
    uint32_t v = 0;
    asm volatile("s_getreg_b32 %0, hwreg(HW_REG_SHADER_CYCLES)" : "=s"(v));
    return v;
}

__device__ __forceinline__ uint32_t cycles_since(uint32_t t0) {
    return (shader_cycles() - t0) & 0xFFFFFu;
}

__global__ void k_verify(uint32_t bytes, uint32_t* ok) {
    uint32_t words = bytes >> 2;
    uint32_t lane = threadIdx.x;
    uint32_t bad = 0;
    uint32_t starts[3] = {0u, words > 512u ? words / 2u - 128u : 0u, words > 256u ? words - 256u : 0u};
    for (int r = 0; r < 3; ++r) {
        uint32_t base = starts[r];
        for (uint32_t i = lane; i < 256u && base + i < words; i += blockDim.x)
            smem[base + i] = (base + i) ^ 0xA5A55A5Au;
    }
    __syncthreads();
    for (int r = 0; r < 3; ++r) {
        uint32_t base = starts[r];
        for (uint32_t i = lane; i < 256u && base + i < words; i += blockDim.x)
            if (smem[base + i] != ((base + i) ^ 0xA5A55A5Au)) bad = 1;
    }
    if (bad) atomicExch(ok, 0u);
}

__global__ void k_resident(uint32_t bytes, uint32_t spins, int* active, int* peak, uint32_t* sink) {
    if (threadIdx.x == 0) {
        smem[0] = blockIdx.x;
        if (bytes >= 8) smem[(bytes >> 2) - 1] = blockIdx.x ^ 0x12345678u;
        int cur = atomicAdd(active, 1) + 1;
        atomicMax(peak, cur);
    }
    __syncthreads();
    uint32_t v = threadIdx.x + blockIdx.x;
    for (uint32_t i = 0; i < spins; ++i)
        asm volatile("v_xor_b32 %0, 1, %0\n v_xor_b32 %0, 1, %0\n" : "+v"(v));
    __syncthreads();
    if (threadIdx.x == 0) {
        sink[blockIdx.x & 63u] = v + smem[0];
        atomicSub(active, 1);
    }
}

// 16 independent ds_read_b32, then one lgkmcnt wait. addr = lane * stride.
__global__ void k_stride(uint32_t stride, uint32_t iters, uint32_t* ticks, uint32_t* sink) {
    uint32_t addr = threadIdx.x * stride;
    uint32_t r0 = 0, r1 = 0, r2 = 0, r3 = 0, r4 = 0, r5 = 0, r6 = 0, r7 = 0;
    uint32_t r8 = 0, r9 = 0, r10 = 0, r11 = 0, r12 = 0, r13 = 0, r14 = 0, r15 = 0;
    for (uint32_t i = threadIdx.x; i < 4096u; i += 32u) smem[i] = i;
    __syncthreads();
    uint32_t t0 = threadIdx.x == 0 ? shader_cycles() : 0;
    for (uint32_t n = 0; n < iters; ++n) {
        asm volatile(
            "ds_read_b32 %0, %16\n ds_read_b32 %1, %16\n ds_read_b32 %2, %16\n ds_read_b32 %3, %16\n"
            "ds_read_b32 %4, %16\n ds_read_b32 %5, %16\n ds_read_b32 %6, %16\n ds_read_b32 %7, %16\n"
            "ds_read_b32 %8, %16\n ds_read_b32 %9, %16\n ds_read_b32 %10, %16\n ds_read_b32 %11, %16\n"
            "ds_read_b32 %12, %16\n ds_read_b32 %13, %16\n ds_read_b32 %14, %16\n ds_read_b32 %15, %16\n"
            : "+v"(r0), "+v"(r1), "+v"(r2), "+v"(r3), "+v"(r4), "+v"(r5), "+v"(r6), "+v"(r7),
              "+v"(r8), "+v"(r9), "+v"(r10), "+v"(r11), "+v"(r12), "+v"(r13), "+v"(r14), "+v"(r15)
            : "v"(addr)
            : "memory");
    }
    asm volatile("s_waitcnt lgkmcnt(0)" ::: "memory");
    if (threadIdx.x == 0) ticks[0] = cycles_since(t0);
    if (threadIdx.x == 0)
        sink[0] = r0 + r1 + r2 + r3 + r4 + r5 + r6 + r7 + r8 + r9 + r10 + r11 + r12 + r13 + r14 + r15;
}

// Serial round trip: wait after every read.
__global__ void k_latency(uint32_t* ticks, uint32_t* sink) {
    uint32_t addr = threadIdx.x * 4u;
    uint32_t d = 0;
    for (uint32_t i = threadIdx.x; i < 1024u; i += 32u) smem[i] = i + 1u;
    __syncthreads();
    uint32_t t0 = threadIdx.x == 0 ? shader_cycles() : 0;
    for (uint32_t n = 0; n < 64u; ++n) {
        asm volatile("ds_read_b32 %0, %1\n s_waitcnt lgkmcnt(0)" : "+v"(d) : "v"(addr) : "memory");
    }
    if (threadIdx.x == 0) ticks[0] = cycles_since(t0);
    if (threadIdx.x == 0) sink[0] = d;
}

// waves in one workgroup. split=0: every wave reads lane*4. split=1: each wave uses its own 256B region.
__global__ void k_waves(uint32_t iters, uint32_t split, uint32_t* ticks, uint32_t* sink) {
    uint32_t lane = threadIdx.x & 31u;
    uint32_t wave = threadIdx.x >> 5;
    uint32_t addr = lane * 4u + (split ? wave * 256u : 0u);
    uint32_t r0 = 0, r1 = 0, r2 = 0, r3 = 0, r4 = 0, r5 = 0, r6 = 0, r7 = 0;
    for (uint32_t i = threadIdx.x; i < 4096u; i += blockDim.x) smem[i] = i;
    __syncthreads();
    uint32_t t0 = threadIdx.x == 0 ? shader_cycles() : 0;
    for (uint32_t n = 0; n < iters; ++n) {
        asm volatile(
            "ds_read_b32 %0, %8\n ds_read_b32 %1, %8\n ds_read_b32 %2, %8\n ds_read_b32 %3, %8\n"
            "ds_read_b32 %4, %8\n ds_read_b32 %5, %8\n ds_read_b32 %6, %8\n ds_read_b32 %7, %8\n"
            : "+v"(r0), "+v"(r1), "+v"(r2), "+v"(r3), "+v"(r4), "+v"(r5), "+v"(r6), "+v"(r7)
            : "v"(addr)
            : "memory");
    }
    asm volatile("s_waitcnt lgkmcnt(0)" ::: "memory");
    if (threadIdx.x == 0) ticks[0] = cycles_since(t0);
    sink[threadIdx.x & 63u] = r0 + r1 + r2 + r3 + r4 + r5 + r6 + r7;
}

__global__ void k_chip(uint32_t iters, uint32_t* sink) {
    uint32_t lane = threadIdx.x & 31u;
    uint32_t wave = threadIdx.x >> 5;
    uint32_t addr = lane * 4u + wave * 256u;
    uint32_t r0 = 0, r1 = 0, r2 = 0, r3 = 0, r4 = 0, r5 = 0, r6 = 0, r7 = 0;
    for (uint32_t i = threadIdx.x; i < 2048u; i += blockDim.x) smem[i] = i;
    __syncthreads();
    for (uint32_t n = 0; n < iters; ++n) {
        asm volatile(
            "ds_read_b32 %0, %8\n ds_read_b32 %1, %8\n ds_read_b32 %2, %8\n ds_read_b32 %3, %8\n"
            "ds_read_b32 %4, %8\n ds_read_b32 %5, %8\n ds_read_b32 %6, %8\n ds_read_b32 %7, %8\n"
            : "+v"(r0), "+v"(r1), "+v"(r2), "+v"(r3), "+v"(r4), "+v"(r5), "+v"(r6), "+v"(r7)
            : "v"(addr)
            : "memory");
    }
    asm volatile("s_waitcnt lgkmcnt(0)" ::: "memory");
    if (threadIdx.x == 0) sink[blockIdx.x & 63u] = r0 + r7;
}

using Pack = uint32_t __attribute__((ext_vector_type(4)));

// One wave, lane-private aligned addresses. Include lgkmcnt(0) after every
// instruction so a later DS request cannot hide the current one's latency.
template <typename T, bool Write, int N>
__global__ void k_completion(uint32_t* ticks) {
    uint32_t addr = threadIdx.x * sizeof(T);
    for (unsigned i = threadIdx.x; i < 32 * sizeof(T) / 4; i += 32) smem[i] = i;
    __syncthreads();
    T value{};
    uint32_t start, end;
#define TIME_DS(instruction) asm volatile( \
        "s_waitcnt lgkmcnt(0)\n s_getreg_b32 %[start], hwreg(HW_REG_SHADER_CYCLES)\n" \
        ".rept %c[n]\n " instruction "\n s_waitcnt lgkmcnt(0)\n .endr\n" \
        "s_getreg_b32 %[end], hwreg(HW_REG_SHADER_CYCLES)" \
        : [start]"=&s"(start), [end]"=s"(end), [v]"+&v"(value) \
        : [n]"n"(N), [addr]"v"(addr) : "memory")
    if constexpr (Write && sizeof(T) == 16) TIME_DS("ds_write_b128 %[addr], %[v]");
    else if constexpr (Write) TIME_DS("ds_write_b32 %[addr], %[v]");
    else if constexpr (sizeof(T) == 16) TIME_DS("ds_read_b128 %[v], %[addr]");
    else TIME_DS("ds_read_b32 %[v], %[addr]");
#undef TIME_DS
    if (threadIdx.x == 0) ticks[0] = (end - start) & 0xFFFFFu;
}

template <typename T, bool Write, typename ReadTicks>
static void print_completion(uint32_t* ticks, ReadTicks read_ticks) {
    auto short_run = [&]() { k_completion<T, Write, 32><<<1, 32, 32 * sizeof(T)>>>(ticks); };
    auto long_run = [&]() { k_completion<T, Write, 96><<<1, 32, 32 * sizeof(T)>>>(ticks); };
    read_ticks(long_run);
    std::array<double, 7> slopes;
    for (double& slope : slopes) {
        uint32_t low = read_ticks(short_run);
        slope = (double(read_ticks(long_run)) - low) / 64;
    }
    std::sort(slopes.begin(), slopes.end());
    std::printf("COMPLETION {\"op\":\"%s\",\"width_B\":%zu,\"cycles\":%.4f}\n",
                Write ? "write" : "read", sizeof(T), slopes[slopes.size() / 2]);
}

// Each wave accesses contiguous, lane-private words/packs, eight independent
// instructions per burst. Keep the read and write rates separate.
template <typename T, bool Write>
__global__ void k_lds_stream(uint32_t iters) {
    for (unsigned j = threadIdx.x; j < 8 * blockDim.x * sizeof(T) / 4; j += blockDim.x)
        smem[j] = j;
    __syncthreads();
    const T zero = {};
    for (unsigned i = 0; i < iters; ++i) {
        T values[8];
        #pragma unroll
        for (unsigned j = 0; j < 8; ++j) {
            uint32_t addr = (threadIdx.x + j * blockDim.x) * sizeof(T);
            if constexpr (!Write)
                asm volatile("ds_read_b128 %0, %1" : "=&v"(values[j]) : "v"(addr) : "memory");
            else if constexpr (sizeof(T) == 16)
                asm volatile("ds_write_b128 %0, %1" :: "v"(addr), "v"(zero) : "memory");
            else
                asm volatile("ds_write_b32 %0, %1" :: "v"(addr), "v"(zero) : "memory");
        }
        if constexpr (Write)
            asm volatile("s_waitcnt lgkmcnt(0)" ::: "memory");
        else
            asm volatile("s_waitcnt lgkmcnt(0)" :: "v"(values[0]), "v"(values[1]), "v"(values[2]), "v"(values[3]),
                          "v"(values[4]), "v"(values[5]), "v"(values[6]), "v"(values[7]) : "memory");
    }
}

template <typename T, bool Write>
static int stream_rate(uint32_t groups, hipEvent_t start, hipEvent_t stop) {
    constexpr unsigned block = 256, iters = 4096, bytes = block * 8 * sizeof(T);
    auto launch = [&]() {
        hipLaunchKernelGGL((k_lds_stream<T, Write>), dim3(groups), dim3(block), bytes, 0, iters);
    };
    launch();
    HIP(hipGetLastError());
    float best = 1e9f;
    for (int i = 0; i < 3; ++i) {
        HIP(hipEventRecord(start));
        launch();
        HIP(hipGetLastError());
        HIP(hipEventRecord(stop));
        HIP(hipEventSynchronize(stop));
        float ms = 0;
        HIP(hipEventElapsedTime(&ms, start, stop));
        if (ms > 0) best = std::min(ms, best);
    }
    std::printf("STREAM {\"op\":\"%s\",\"width_B\":%zu,\"groups\":%u,\"threads\":%u,"
                "\"iters\":%u,\"ms\":%.6f,\"gbps\":%.3f}\n", Write ? "write" : "read", sizeof(T),
                groups, block, iters, best, double(groups) * bytes * iters / (best * 1e6));
    return 0;
}

static bool allow(const void* fn, uint32_t bytes) {
    hipError_t e = hipFuncSetAttribute(fn, hipFuncAttributeMaxDynamicSharedMemorySize, static_cast<int>(bytes));
    if (e != hipSuccess) {
        (void)hipGetLastError();
        return false;
    }
    return true;
}

static int pick() {
    int n = 0;
    HIP(hipGetDeviceCount(&n));
    for (int i = 0; i < n; ++i) {
        hipDeviceProp_t p{};
        HIP(hipGetDeviceProperties(&p, i));
        if (std::strncmp(p.gcnArchName, "gfx1100", 7) != 0) continue;
        HIP(hipSetDevice(i));
        int block_attr = 0, mp_attr = 0;
        (void)hipDeviceGetAttribute(&block_attr, hipDeviceAttributeMaxSharedMemoryPerBlock, i);
        (void)hipDeviceGetAttribute(&mp_attr, hipDeviceAttributeMaxSharedMemoryPerMultiprocessor, i);
        std::printf(
            "DEVICE {\"index\":%d,\"name\":\"%s\",\"arch\":\"%s\",\"mp\":%d,\"warp\":%d,"
            "\"shared_per_block\":%zu,\"shared_per_mp\":%zu,\"attr_block\":%d,\"attr_mp\":%d,"
            "\"max_threads_per_block\":%d}\n",
            i, p.name, p.gcnArchName, p.multiProcessorCount, p.warpSize, p.sharedMemPerBlock,
            p.maxSharedMemoryPerMultiProcessor, block_attr, mp_attr, p.maxThreadsPerBlock);
        return 0;
    }
    std::fprintf(stderr, "no gfx1100\n");
    return 2;
}

// Repeated barriers after joining the waves, measured on wave 0 in GFX clock cycles.
__global__ void k_barriers(uint32_t* ticks) {
    __syncthreads();
    uint32_t start = shader_cycles();
    #pragma unroll
    for (unsigned i = 0; i < 128; ++i)
        asm volatile("s_barrier" ::: "memory");
    uint32_t elapsed = cycles_since(start);
    if (threadIdx.x == 0) ticks[0] = elapsed;
}

int main() {
    if (int rc = pick()) return rc;
    int dev = 0;
    HIP(hipGetDevice(&dev));
    hipDeviceProp_t p{};
    HIP(hipGetDeviceProperties(&p, dev));

    uint32_t* d_ok = nullptr;
    int *d_active = nullptr, *d_peak = nullptr;
    uint32_t* d_sink = nullptr;
    uint32_t* d_ticks = nullptr;
    HIP(hipMalloc(&d_ok, 4));
    HIP(hipMalloc(&d_active, 4));
    HIP(hipMalloc(&d_peak, 4));
    HIP(hipMalloc(&d_sink, 256 * 4));
    HIP(hipMalloc(&d_ticks, 4));

    uint32_t max_bytes = 0;
    for (uint32_t kb : {16u, 32u, 48u, 64u, 80u, 96u, 128u, 160u}) {
        uint32_t bytes = kb << 10;
        if (!allow((const void*)k_verify, bytes)) break;
        uint32_t one = 1;
        HIP(hipMemcpy(d_ok, &one, 4, hipMemcpyHostToDevice));
        hipLaunchKernelGGL(k_verify, dim3(1), dim3(32), bytes, 0, bytes, d_ok);
        if (hipGetLastError() != hipSuccess || hipDeviceSynchronize() != hipSuccess) {
            (void)hipGetLastError();
            break;
        }
        uint32_t ok = 0;
        HIP(hipMemcpy(&ok, d_ok, 4, hipMemcpyDeviceToHost));
        if (!ok) break;
        max_bytes = bytes;
    }
    std::printf("CAP {\"max_wg_bytes\":%u}\n", max_bytes);

    int grid = std::min(std::max(p.multiProcessorCount * 16, 32), 2048);
    for (uint32_t kb : {8u, 16u, 32u, 48u, 64u}) {
        uint32_t bytes = kb << 10;
        if (bytes > max_bytes) continue;
        if (!allow((const void*)k_resident, bytes)) continue;
        int best = 0;
        for (int rep = 0; rep < 3; ++rep) {
            int zero = 0;
            HIP(hipMemcpy(d_active, &zero, 4, hipMemcpyHostToDevice));
            HIP(hipMemcpy(d_peak, &zero, 4, hipMemcpyHostToDevice));
            hipLaunchKernelGGL(k_resident, dim3(grid), dim3(32), bytes, 0, bytes, 40000u, d_active, d_peak, d_sink);
            if (hipGetLastError() != hipSuccess || hipDeviceSynchronize() != hipSuccess) {
                (void)hipGetLastError();
                break;
            }
            int m = 0;
            HIP(hipMemcpy(&m, d_peak, 4, hipMemcpyDeviceToHost));
            best = std::max(best, m);
        }
        double per = double(best) / double(p.multiProcessorCount);
        std::printf("CONC {\"kb\":%u,\"max_wgs\":%d,\"per_mp\":%.2f,\"kb_per_mp\":%.1f}\n", kb, best, per, per * kb);
    }

    if (!allow((const void*)k_stride, 16u << 10) || !allow((const void*)k_latency, 16u << 10)) {
        std::fprintf(stderr, "cannot reserve 16KB LDS\n");
        return 2;
    }
    auto ticks_of = [&](auto launch) -> uint32_t {
        launch();
        hipError_t err = hipGetLastError();
        if (err == hipSuccess) err = hipDeviceSynchronize();
        if (err != hipSuccess) {
            std::fprintf(stderr, "lds bench: %s\n", hipGetErrorString(err));
            std::exit(2);
        }
        uint32_t t = 0;
        err = hipMemcpy(&t, d_ticks, 4, hipMemcpyDeviceToHost);
        if (err != hipSuccess) {
            std::fprintf(stderr, "lds bench: %s\n", hipGetErrorString(err));
            std::exit(2);
        }
        return t;
    };
    for (unsigned waves = 1; waves <= 32; ++waves) {
        uint32_t best = UINT32_MAX;
        for (int sample = 0; sample < 3; ++sample) {
            best = std::min(best, ticks_of([&]() {
                hipLaunchKernelGGL(k_barriers, dim3(1), dim3(waves * 32), 0, 0, d_ticks);
            }));
        }
        std::printf("BARRIER {\"waves\":%u,\"cycles\":%.3f}\n", waves, best / 128.0);
    }
    for (uint32_t stride : {4u, 8u, 16u, 32u, 64u, 128u, 256u}) {
        uint32_t iters = 512;
        uint32_t t = ticks_of([&]() {
            hipLaunchKernelGGL(k_stride, dim3(1), dim3(32), 16u << 10, 0, stride, iters, d_ticks, d_sink);
        });
        double cyc = double(t) / double(iters * 16u);
        std::printf("STRIDE {\"stride\":%u,\"cycles_per_inst\":%.3f}\n", stride, cyc);
    }
    uint32_t lat = ticks_of([&]() {
        hipLaunchKernelGGL(k_latency, dim3(1), dim3(32), 16u << 10, 0, d_ticks, d_sink);
    });
    std::printf("LAT {\"cycles\":%.3f}\n", double(lat) / 64.0);
    print_completion<uint32_t, false>(d_ticks, ticks_of);
    print_completion<Pack, false>(d_ticks, ticks_of);
    print_completion<uint32_t, true>(d_ticks, ticks_of);
    print_completion<Pack, true>(d_ticks, ticks_of);

    if (!allow((const void*)k_waves, 32u << 10)) return 2;
    for (uint32_t split : {0u, 1u}) {
        for (uint32_t waves : {1u, 2u, 4u, 8u}) {
            uint32_t iters = 1024;
            uint32_t t = ticks_of([&]() {
                hipLaunchKernelGGL(k_waves, dim3(1), dim3(waves * 32u), 32u << 10, 0, iters, split, d_ticks, d_sink);
            });
            double cyc = double(t) / double(iters * 8u);
            std::printf("WAVE {\"waves\":%u,\"split\":%u,\"cycles_per_inst\":%.3f}\n", waves, split, cyc);
        }
    }

    uint32_t chip_lds = std::min(max_bytes, 32u << 10);
    if (!allow((const void*)k_chip, chip_lds)) return 2;
    uint32_t block = 256;
    uint32_t waves = block / 32u;
    uint32_t cgrid = uint32_t(p.multiProcessorCount) * 4u;
    uint32_t iters = 20000u;
    hipEvent_t e0, e1;
    HIP(hipEventCreate(&e0));
    HIP(hipEventCreate(&e1));
    hipLaunchKernelGGL(k_chip, dim3(cgrid), dim3(block), chip_lds, 0, 1000u, d_sink);
    HIP(hipDeviceSynchronize());
    double best = 1e9;
    for (int r = 0; r < 3; ++r) {
        HIP(hipEventRecord(e0));
        hipLaunchKernelGGL(k_chip, dim3(cgrid), dim3(block), chip_lds, 0, iters, d_sink);
        HIP(hipEventRecord(e1));
        HIP(hipGetLastError());
        HIP(hipEventSynchronize(e1));
        float ms = 0;
        HIP(hipEventElapsedTime(&ms, e0, e1));
        if (ms > 0.f && ms < best) best = ms;
    }
    double bytes = double(cgrid) * double(waves) * double(iters) * 8.0 * 32.0 * 4.0;
    double gbps = bytes / (best * 1e-3) / 1e9;
    std::printf("CHIP {\"grid\":%u,\"block\":%u,\"iters\":%u,\"ms\":%.3f,\"gbps\":%.2f,\"lds_bytes\":%u}\n",
                cgrid, block, iters, best, gbps, chip_lds);
    if (stream_rate<Pack, false>(cgrid, e0, e1) || stream_rate<Pack, true>(cgrid, e0, e1)
        || stream_rate<uint32_t, true>(cgrid, e0, e1)) return 2;
    return 0;
}
