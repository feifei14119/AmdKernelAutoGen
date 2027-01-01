// Isolated clock probe. Only the pinned 48-TG, 96x96x32 full-tile fixture.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <hip/hip_runtime.h>
#include <vector>
#define CHECK(x)                                                                                   \
    do {                                                                                           \
        hipError_t e = (x);                                                                        \
        if (e != hipSuccess) {                                                                     \
            fprintf(stderr, "%s: %s\n", #x, hipGetErrorString(e));                                 \
            exit(1);                                                                               \
        }                                                                                          \
    } while (0)
int main(int argc, char **argv) {
    if (argc != 7)
        return 1;
    hipDeviceProp_t p{};
    CHECK(hipGetDeviceProperties(&p, 0));
    if (strncmp(p.gcnArchName, "gfx1100", 7) || p.warpSize != 32 || p.multiProcessorCount != 48)
        return 1;
    int freq = 0;
    CHECK(hipDeviceGetAttribute(&freq, hipDeviceAttributeWallClockRate, 0));
    int m = 576, n = 768, k = 32 * atoi(argv[5]);
    if (k < 640 || k > 1920 || (k - 640) % 256)
        return 1;
    unsigned count = m * n, extra = 48 * 128 * 12;
    std::vector<_Float16> x(m * k), y(n * k);
    for (size_t i = 0; i < x.size(); ++i)
        x[i] = (int(i * 47 % 103) - 51) / 128.f;
    for (size_t i = 0; i < y.size(); ++i)
        y[i] = (int(i * 19 % 79) - 39) / 128.f;
    void *a, *b, *c;
    CHECK(hipMalloc(&a, x.size() * 2));
    CHECK(hipMalloc(&b, y.size() * 2));
    CHECK(hipMalloc(&c, (count + extra) * 4));
    CHECK(hipMemcpy(a, x.data(), x.size() * 2, hipMemcpyHostToDevice));
    CHECK(hipMemcpy(b, y.data(), y.size() * 2, hipMemcpyHostToDevice));
    void *args[] = {&a, &b, &c, &m, &n, &k, &k, &k, &n};
    hipModule_t mod[2];
    hipFunction_t fn[2];
    for (int i = 0; i < 2; ++i) {
        CHECK(hipModuleLoad(&mod[i], argv[i + 1]));
        CHECK(hipModuleGetFunction(&fn[i], mod[i], argv[3]));
    }
    auto launch = [&](int i) {
        CHECK(hipModuleLaunchKernel(fn[i], 48, 1, 1, 128, 1, 1, 0, nullptr, args, nullptr));
    };
    std::vector<unsigned> ref(count), out(count + extra);
    CHECK(hipMemset(c, 0xa5, count * 4));
    launch(0);
    CHECK(hipMemcpy(ref.data(), c, count * 4, hipMemcpyDeviceToHost));
    CHECK(hipMemset(c, 0x5a, (count + extra) * 4));
    auto readback = [&]() {
        CHECK(hipMemcpy(out.data(), c, out.size() * 4, hipMemcpyDeviceToHost));
        if (!strcmp(argv[4], "gemm") && memcmp(ref.data(), out.data(), count * 4))
            exit(2);
        for (unsigned i = count; i < out.size(); ++i)
            if (out[i] != out[count + ((i - count) / 384) * 384 + ((i - count) % 12)])
                exit(3);
    };
    launch(1);
    readback();
    hipEvent_t start, stop;
    CHECK(hipEventCreate(&start));
    CHECK(hipEventCreate(&stop));
    int traced = atoi(argv[6]);
    if (traced == 2) {
        // Time the original code object only after checking the instrumented copy.
        for (int j = 0; j < 10; ++j) {
            CHECK(hipEventRecord(start));
            for (int i = 0; i < 512; ++i) launch(0);
            CHECK(hipEventRecord(stop));
            CHECK(hipEventSynchronize(stop));
            float ms;
            CHECK(hipEventElapsedTime(&ms, start, stop));
            printf("{\"original_us\":%.10g}\n", ms * 1000. / 512);
        }
    }
    for (int j = 0; j < (traced == 1 ? 1 : 10); ++j) {
        CHECK(hipEventRecord(start));
        int batch = traced == 1 ? 1 : 512;
        for (int i = 0; i < batch; ++i)
            launch(1);
        CHECK(hipEventRecord(stop));
        CHECK(hipEventSynchronize(stop));
        float ms;
        CHECK(hipEventElapsedTime(&ms, start, stop));
        readback();
        printf("{\"khz\":%d,\"us\":%.10g,\"waves\":[", freq, ms * 1000. / batch);
        for (int w = 0; w < 192; ++w) {
            printf("%s[", w ? "," : "");
            for (int i = 0; i < 12; ++i)
                printf("%s%u", i ? "," : "", out[count + w * 384 + i]);
            printf("]");
        }
        puts("]}");
    }
    CHECK(hipEventDestroy(start));
    CHECK(hipEventDestroy(stop));
    for (auto h : mod)
        CHECK(hipModuleUnload(h));
    CHECK(hipFree(a));
    CHECK(hipFree(b));
    CHECK(hipFree(c));
}
