#include <hip/hip_runtime.h>
#include <cstdio>
#include <cstring>
#include <vector>
#define CHECK(x) do { if (auto err=(x); err!=hipSuccess) {fprintf(stderr,"%s: %s\n",#x,hipGetErrorString(err));return 1;} } while(0)
struct Sample { unsigned ticks, id; };
#include "kernels.inc"
int main() {
    hipDeviceProp_t dev{};
    CHECK(hipGetDeviceProperties(&dev,0));
    if (strncmp(dev.gcnArchName,"gfx1100",7) || dev.warpSize!=32 || dev.multiProcessorCount!=48) return 1;
    unsigned char *input,*output;
    Sample *data;
    CHECK(hipMalloc(&input,512u<<20));
    CHECK(hipMalloc(&output,512u<<20));
    CHECK(hipMalloc(&data,96*32*sizeof(Sample)));
    CHECK(hipMemset(input,0x35,512u<<20));
    CHECK(hipMemset(output,0,512u<<20));
    int k,blocks,waves,bytes,step,warm,lo;
    while(scanf("%d%d%d%d%d%d%d",&k,&blocks,&waves,&bytes,&step,&warm,&lo)==7) {
        if ((size_t)blocks*bytes>(512u<<20) || blocks>96 || waves>32 || step>bytes || bytes%step) return 2;
        std::vector<Sample> host(blocks*waves);
        for (int sample=0; sample<6; sample++) for(int h: {1,3,2}) {
            int n=lo*(sample%2 ? 4-h:h);
            void *args[]={&input,&output,&data,&bytes,&step,&warm,&n};
            CHECK(hipLaunchKernel(funcs[k],dim3(blocks),dim3(32*waves),args,blocks>48?32768:65536,0));
            CHECK(hipMemcpy(host.data(),data,host.size()*sizeof(Sample),hipMemcpyDeviceToHost));
            printf("%d %d",sample,n);
            for(auto s:host) printf(" %u %u",s.id,s.ticks);
            puts("");
        }
        fflush(stdout);
    }
    CHECK(hipFree(input)); CHECK(hipFree(output)); CHECK(hipFree(data));
    return 0;
}
