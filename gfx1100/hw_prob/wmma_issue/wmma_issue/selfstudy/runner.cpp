// Micro-benchmark launcher for self-study kernels (ATT capture, not timing).
//   runner CASE.co SYMBOL [workgroups=1024] [launches=4] [threads=32]
// Kernarg = {u32* out, const u32* in}; both buffers are 4 MiB, `in` holds 1.0f.
// SELFSTUDY_DUMP=FILE writes the whole `out` buffer after the last launch (correctness probes).
// Kernels raise their LDS request so one workgroup fits per CU; trace the last
// launch (--kernel-iteration-range "[N-N]") for a warm instruction cache.
#include <hip/hip_runtime.h>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

static void check(hipError_t e, const char* what) {
    if (e != hipSuccess) {
        std::fprintf(stderr, "%s: %s\n", what, hipGetErrorString(e));
        std::exit(2);
    }
}
#define HIP(x) check((x), #x)

int main(int argc, char** argv) {
    if (argc < 3) {
        std::fprintf(stderr, "usage: runner CASE.co SYMBOL [workgroups] [launches] [threads]\n");
        return 2;
    }
    const int groups = argc > 3 ? std::atoi(argv[3]) : 1024;
    const int launches = argc > 4 ? std::atoi(argv[4]) : 4;
    const int threads = argc > 5 ? std::atoi(argv[5]) : 32;
    int devices = 0, selected = -1;
    HIP(hipGetDeviceCount(&devices));
    for (int i = 0; i < devices; ++i) {
        hipDeviceProp_t prop{};
        HIP(hipGetDeviceProperties(&prop, i));
        if (std::strncmp(prop.gcnArchName, "gfx1100", 7) == 0 &&
            (prop.gcnArchName[7] == '\0' || prop.gcnArchName[7] == ':')) {
            selected = i;
            break;
        }
    }
    if (selected < 0) {
        std::fprintf(stderr, "No visible gfx1100 GPU; check HIP_VISIBLE_DEVICES/ROCR_VISIBLE_DEVICES\n");
        return 2;
    }
    HIP(hipSetDevice(selected));
    hipStream_t stream = nullptr;
    if (const char* mask_text = std::getenv("SELFSTUDY_CU_MASK")) {
        char* end = nullptr;
        const auto mask = std::strtoull(mask_text, &end, 0);
        if (!mask || !end || *end) {
            std::fprintf(stderr, "SELFSTUDY_CU_MASK must be a nonzero 64-bit integer\n");
            return 2;
        }
        hipDeviceProp_t prop{};
        HIP(hipGetDeviceProperties(&prop, selected));
        std::vector<uint32_t> bits((prop.multiProcessorCount + 31) / 32, 0);
        bits[0] = static_cast<uint32_t>(mask);
        if (bits.size() > 1) bits[1] = static_cast<uint32_t>(mask >> 32);
        HIP(hipExtStreamCreateWithCUMask(&stream, bits.size(), bits.data()));
    }
    const size_t bytes = 4u << 20;
    hipModule_t module;
    hipFunction_t function;
    HIP(hipModuleLoad(&module, argv[1]));
    HIP(hipModuleGetFunction(&function, module, argv[2]));
    void *out = nullptr, *in = nullptr;
    HIP(hipMalloc(&out, bytes));
    HIP(hipMalloc(&in, bytes));
    std::vector<float> ones(bytes / 4, 1.0f);
    HIP(hipMemcpy(in, ones.data(), bytes, hipMemcpyHostToDevice));
    HIP(hipMemset(out, 0, bytes));
    struct { void* out; void* in; } args{out, in};
    size_t size = sizeof(args);
    void* config[] = {HIP_LAUNCH_PARAM_BUFFER_POINTER, &args, HIP_LAUNCH_PARAM_BUFFER_SIZE, &size,
                      HIP_LAUNCH_PARAM_END};
    for (int i = 0; i < launches; ++i) {
        HIP(hipModuleLaunchKernel(function, groups, 1, 1, threads, 1, 1, 0, stream, nullptr, config));
        HIP(hipDeviceSynchronize());
    }
    uint32_t first = 0;
    HIP(hipMemcpy(&first, out, 4, hipMemcpyDeviceToHost));
    if (const char* dump = std::getenv("SELFSTUDY_DUMP")) {   // whole `out` buffer -> file
        std::vector<uint32_t> host(bytes / 4);
        HIP(hipMemcpy(host.data(), out, bytes, hipMemcpyDeviceToHost));
        FILE* f = std::fopen(dump, "wb");
        if (!f || std::fwrite(host.data(), 1, bytes, f) != bytes) {
            std::fprintf(stderr, "cannot write %s\n", dump);
            return 2;
        }
        std::fclose(f);
    }
    std::printf("%s groups=%d launches=%d out0=0x%08x\n", argv[2], groups, launches, first);
    HIP(hipFree(out));
    HIP(hipFree(in));
    HIP(hipModuleUnload(module));
    if (stream) HIP(hipStreamDestroy(stream));
    return 0;
}
