#include <hip/hip_runtime.h>
#include <cstring>
#include <cstdlib>
#include <cstdio>
#include <vector>
#include "loops.inc"

#define CHECK(x) do { auto e = (x); if (e != hipSuccess) { \
    fprintf(stderr, "%s: %s\n", #x, hipGetErrorString(e)); return 1; } } while (0)

int main(int argc, char** argv) {
    hipDeviceProp_t dev{};
    CHECK(hipGetDeviceProperties(&dev, 0));
    if ((argc != 2 && !(argc == 3 && !strcmp(argv[2], "long"))) || strncmp(dev.gcnArchName, "gfx1100", 7) || dev.warpSize != 32 ||
        dev.multiProcessorCount != 48) return 1;
    unsigned *ticks, *input;
    std::vector<unsigned> values(cases * 48 * waves);
#ifdef SAVE_PHASE
    values.resize(2 * values.size());
#endif
    CHECK(hipMalloc(&ticks, values.size()*4));
    CHECK(hipMalloc(&input, 48*32768));
    CHECK(hipMemset(input, 0, 48*32768));
    FILE* file = fopen(argv[1], "wx");
    if (!file) return 1;
    for (int count : {16, 64, 40}) {
        if (argc == 3) count = count == 16 ? 64 : (count == 64 ? 320 : 192);
        for (int sample = 0; sample < 6; ++sample) {
#ifdef RUNTIME_PHASE
            const char* flag = std::getenv("FF_PHASE_MASK");
            if (!flag || (strcmp(flag, "0") && strcmp(flag, "32"))) return 1;
            mixed_loop<<<48, 32*waves, 65536>>>(ticks, input, count, std::atoi(flag));
#else
            mixed_loop<<<48, 32*waves, 65536>>>(ticks, input, count);
#endif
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
