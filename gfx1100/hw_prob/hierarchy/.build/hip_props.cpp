
#include <hip/hip_runtime.h>
#include <cstdio>
int main() {
    int n = 0;
    if (hipGetDeviceCount(&n) != hipSuccess) return 1;
    for (int i = 0; i < n; ++i) {
        hipDeviceProp_t p{};
        if (hipGetDeviceProperties(&p, i) != hipSuccess) return 2;
        std::printf("%d|%s|%s|%d|%d|%zu|%zu|%zu|%d|%d|%d|%d|%d|%d\n",
                    i, p.name, p.gcnArchName, p.multiProcessorCount, p.warpSize,
                    p.totalGlobalMem, p.sharedMemPerBlock, p.sharedMemPerMultiprocessor,
                    p.l2CacheSize, p.memoryBusWidth, p.pciDomainID, p.pciBusID,
                    p.pciDeviceID, p.regsPerMultiprocessor);
    }
    return 0;
}
