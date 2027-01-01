// Empty module dispatch using a nine-argument wave32 launch ABI (three pointers and six integers).
#include <hip/hip_runtime.h>
#ifdef DEVICE_KERNEL
extern "C" __global__ void empty9(void*, void*, void*, unsigned, unsigned, unsigned, unsigned,
                                   unsigned, unsigned) {}
#else
#include <algorithm>
#include <fstream>
#include <iostream>
#include <iterator>
#include <string>
#include <vector>

#define HIP(call) do { auto rc = (call); if (rc != hipSuccess) { \
    std::cerr << #call << ": " << hipGetErrorString(rc) << '\n'; return 1; } } while (0)

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    hipDeviceProp_t props{};
    HIP(hipSetDevice(0));
    HIP(hipGetDeviceProperties(&props, 0));
    if (std::string(props.gcnArchName).substr(0, 7) != "gfx1100" ||
        props.warpSize != 32 || props.multiProcessorCount != 48) return 3;
    hipModule_t mod{};
    hipFunction_t fn{};
    std::ifstream file(argv[1], std::ios::binary);
    std::string image((std::istreambuf_iterator<char>(file)), {});
    if (image.empty()) return 4;
    HIP(hipModuleLoadData(&mod, image.data()));
    HIP(hipModuleGetFunction(&fn, mod, "empty9"));
    void* ptr = nullptr;
    unsigned n = 1;
    void* args[] = {&ptr, &ptr, &ptr, &n, &n, &n, &n, &n, &n};
    hipEvent_t begin{}, end{};
    HIP(hipEventCreate(&begin));
    HIP(hipEventCreate(&end));
    std::cout.precision(12);
    for (int mode = 0; mode < 3; ++mode) {
        const unsigned grid = mode == 2 ? 48 : 1;
        const unsigned threads = mode == 2 ? 128 : 32;
        const int repeats = mode == 0 ? 128 : 256;
        std::vector<double> samples;
        for (int j = -16; j < 96; ++j) {
            HIP(hipEventRecord(begin, nullptr));
            for (int i = 0; i < repeats; ++i) {
                HIP(hipModuleLaunchKernel(fn, grid, 1, 1, threads, 1, 1, 0, nullptr, args, nullptr));
            }
            HIP(hipEventRecord(end, nullptr));
            HIP(hipEventSynchronize(end));
            float ms = 0;
            HIP(hipEventElapsedTime(&ms, begin, end));
            if (j >= 0) samples.push_back(ms * 1000.0 / repeats);
        }
        std::sort(samples.begin(), samples.end());
        std::cout << (samples[47] + samples[48]) / 2 << '\n';
    }
    HIP(hipEventDestroy(begin));
    HIP(hipEventDestroy(end));
    HIP(hipModuleUnload(mod));
}
#endif
