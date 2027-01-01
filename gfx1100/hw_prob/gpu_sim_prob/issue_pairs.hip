#include <hip/hip_runtime.h>
#include <unistd.h>
#include <cstring>
#include <cstdio>
#include <vector>
#include "loops.inc"

#define CHECK(x) do { auto e = (x); if (e != hipSuccess) { \
    fprintf(stderr, "%s: %s\n", #x, hipGetErrorString(e)); return 1; } } while (0)

int main(int argc, char** argv) {
    hipDeviceProp_t dev{};
    CHECK(hipGetDeviceProperties(&dev, 0));
    if (argc != 2 || strncmp(dev.gcnArchName, "gfx1100", 7) || dev.warpSize != 32 ||
        dev.multiProcessorCount != 48) return 1;
    unsigned *ticks, *input;
    std::vector<unsigned> values(cases * 48 * waves);
    CHECK(hipMalloc(&ticks, values.size()*4));
    CHECK(hipMalloc(&input, 48*32768));
    if (usleep(5000) != 0) return 1;
    CHECK(hipMemset(input, 0, 48*32768));
    for (int i=0; i<128; ++i)
        mixed_loop<<<48, 32*waves, 65536>>>(ticks, input, 64);
    CHECK(hipGetLastError());
    CHECK(hipDeviceSynchronize());
    FILE* file = fopen(argv[1], "wx");
    if (!file) return 1;
    for (int count : {64, 320, 192}) {
        for (int sample = 0; sample < 6; ++sample) {
            mixed_loop<<<48, 32*waves, 65536>>>(ticks, input, count);
            CHECK(hipGetLastError());
            CHECK(hipMemcpy(values.data(), ticks, values.size()*4, hipMemcpyDeviceToHost));
            fprintf(file,"%d %d",count,sample);
            for (unsigned x : values) fprintf(file," %u",x);
            fputc('\n', file);
        }
    }
    CHECK(hipFree(input));
    CHECK(hipFree(ticks));
    return fclose(file) != 0;
}
