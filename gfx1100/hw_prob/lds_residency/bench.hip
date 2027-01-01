// gfx1100 WGP mode. Extract SE/SA/WGP directly, excluding the CU bit.
#include <hip/hip_runtime.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>

#define CHECK(call) do { hipError_t e = (call); if (e != hipSuccess) { \
    fprintf(stderr, "%s: %s\n", #call, hipGetErrorString(e)); exit(1); } } while (0)

constexpr unsigned ids = 512, repeats = 5, spins = 10000;
struct Count { unsigned active, peak, total; };

template<unsigned Bytes, int Regs>
__global__ void resident(Count *counters, unsigned bytes, unsigned *sink) {
#if defined(__HIP_DEVICE_COMPILE__) && __AMDGCN_CUMODE__
#error Must use WGP mode
#endif
    extern __shared__ unsigned dynamic[];
    __shared__ unsigned fixed[Bytes ? Bytes/4 : 1];
    volatile unsigned *data = Bytes ? fixed : dynamic;
    if constexpr (Regs == 248) asm volatile("" ::: "v247");
    if constexpr (Regs == 240) asm volatile("" ::: "v239");
    if (!threadIdx.x) {
        data[0] = blockIdx.x;
        data[bytes/4-1] = blockIdx.x + 1;
    }
    __syncthreads();
    if (!threadIdx.x) {
        // HW_ID1 fields from ROCm amd_device_functions.h.
        unsigned id = __builtin_amdgcn_s_getreg(23 | (31 << 11));
        unsigned wgp = ((id >> 18) & 7)*32 + ((id >> 16) & 1)*16 + ((id >> 10) & 15);
        Count &c = counters[wgp];
        unsigned live = atomicAdd(&c.active, 1u) + 1;
        atomicMax(&c.peak, live);
        atomicAdd(&c.total, 1u);
        // Bounded hold, no inter-TG barrier or dependency on unscheduled blocks.
        for (unsigned i = 0; i < spins; ++i) asm volatile("s_nop 0");
        atomicSub(&c.active, 1u);
        sink[blockIdx.x] = data[0] ^ data[bytes/4-1];
    }
    __syncthreads();
}

Count *gpu;
unsigned *sink, grid;
bool json, first = true;

template<unsigned Bytes = 0, int Regs = 0>
void measure(int waves, unsigned bytes = Bytes) {
    auto kernel = resident<Bytes, Regs>;
    hipFuncAttributes attr{};
    int api;
    CHECK(hipFuncGetAttributes(&attr, (const void*)kernel));
    unsigned dyn = Bytes ? 0 : bytes;
    CHECK(hipOccupancyMaxActiveBlocksPerMultiprocessor(&api, kernel, waves*32, dyn));
    if (attr.sharedSizeBytes + dyn != bytes || (Regs && attr.numRegs != Regs)) {
        fprintf(stderr, "Unexpected LDS or VGPR usage: %zu + %u, %d vs %d\n",
                attr.sharedSizeBytes, dyn, attr.numRegs, Regs);
        exit(1);
    }
    if (json) {
        printf("%s{\"waves\":%d,\"bytes\":%u,\"static_B\":%zu,\"vgpr\":%d,"
               "\"hip_tg_per_mp\":%d,\"peak_histograms\":[", first ? "" : ",", waves,
               bytes, attr.sharedSizeBytes, attr.numRegs, api);
        first = false;
    } else printf("%2d %5u %6s %3d %3d ", waves, bytes, Bytes ? "static" : "dyn", attr.numRegs, api);
    for (unsigned i = 0; i < repeats; ++i) {
        CHECK(hipMemset(gpu, 0, ids*sizeof(Count)));
        kernel<<<grid, waves*32, dyn>>>(gpu, bytes, sink);
        CHECK(hipGetLastError());
        Count host[ids];
        CHECK(hipMemcpy(host, gpu, sizeof(host), hipMemcpyDeviceToHost));
        std::map<unsigned, unsigned> hist;
        unsigned total = 0;
        for (auto c : host) {
            if (c.active || c.peak > c.total) exit(1);
            total += c.total;
            if (c.peak) ++hist[c.peak];
        }
        if (total != grid) exit(1);
        printf("%s{", i ? "," : "");
        for (auto [peak, count] : hist)
            printf("%s\"%u\":%u", peak == hist.begin()->first ? "" : ",", peak, count);
        printf("}");
    }
    puts(json ? "]}" : "");
}

int main(int argc, char **argv) {
    json = argc == 2 && !strcmp(argv[1], "--json");
    if (argc > 1 && !json) return 2;
    hipDeviceProp_t p{};
    CHECK(hipGetDeviceProperties(&p, 0));
    if (strncmp(p.gcnArchName, "gfx1100", 7) || p.warpSize != 32) return 1;
    grid = p.multiProcessorCount * 32;
    CHECK(hipMalloc(&gpu, ids*sizeof(Count)));
    CHECK(hipMalloc(&sink, grid*sizeof(unsigned)));
    if (json)
        printf("{\"device\":{\"arch\":\"%s\",\"warp\":%d,\"mp\":%d,\"shared_per_mp\":%zu,"
               "\"shared_per_block\":%zu},\"grid\":%u,\"spins\":%u,\"rows\":[",
               p.gcnArchName, p.warpSize, p.multiProcessorCount, p.sharedMemPerMultiprocessor,
               p.sharedMemPerBlock, grid, spins);
    else puts(" W bytes   mode reg HIP {per-WGP peak: WGP count} per run");
    for (int waves : {1, 4, 8, 12})
        for (int kb : {8, 12, 16, 18, 24, 32, 48, 64}) measure(waves, kb*1024);
    for (int bytes : {16388, 20480, 20484, 21504, 21508, 25600, 25604, 26112, 26116, 32772, 43008, 43012, 43520, 43524})
        measure(4, bytes);
    measure<12288, 248>(4);
    measure<24576, 248>(4);
    measure<18432, 240>(4);
    measure<49152, 248>(4);
    measure<65536>(4);
    if (json) puts("]}");
    CHECK(hipFree(gpu));
    CHECK(hipFree(sink));
}
