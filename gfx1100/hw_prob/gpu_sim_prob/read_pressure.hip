// The generator emits fixed VGPR operands and unrolled bursts in bursts.inc.
#include <hip/hip_runtime.h>
#include <cstdio>
#include <cstring>
#include "bursts.inc"

#define CHECK(x) do { auto e = (x); if (e != hipSuccess) { \
    fprintf(stderr, "%s: %s\n", #x, hipGetErrorString(e)); return 1; } } while (0)

int main(int argc, char** argv) {
    if (argc != 2) return 1;
    hipDeviceProp_t dev{};
    CHECK(hipGetDeviceProperties(&dev, 0));
    if (strncmp(dev.gcnArchName, "gfx1100", 7) || dev.warpSize != 32 || dev.multiProcessorCount != 48)
        return 1;
    unsigned *out, values[cases][48*waves];
    CHECK(hipMalloc(&out, sizeof(values)));
    unsigned char *input;
    CHECK(hipMalloc(&input, 256u<<20));
    CHECK(hipMemset(input, 37, 256u<<20));
    for (int i = 0; i < 2; ++i) {
        issue_trace<<<48, 32*waves, 65536>>>(out,input + i*(128u<<20));
        CHECK(hipGetLastError());
        CHECK(hipDeviceSynchronize());
    }
    CHECK(hipMemcpy(values, out, sizeof(values), hipMemcpyDeviceToHost));
    CHECK(hipFree(out));
    CHECK(hipFree(input));
    FILE* f = fopen(argv[1], "w");
    if (!f) return 1;
    for (auto& row : values) {
        for (unsigned v : row) fprintf(f, "%u ", v);
        fputc('\n', f);
    }
    return fclose(f) != 0;
}
