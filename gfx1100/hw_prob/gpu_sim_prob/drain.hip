// One TG, fixed mode, one timestamp per wave. All lanes validate their outputs.
#include <hip/hip_runtime.h>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <algorithm>
#include <random>
#include <vector>
#include "drain.inc"

#define CHECK(call) do { auto e=(call); if(e!=hipSuccess){ \
    fprintf(stderr,"%s: %s\n",#call,hipGetErrorString(e));return 1;} } while(0)

int main(int argc, char **argv) {
    hipDeviceProp_t dev{};
    CHECK(hipGetDeviceProperties(&dev,0));
    if(argc!=2 || strncmp(dev.gcnArchName,"gfx1100",7) || dev.warpSize!=32) return 1;
    constexpr unsigned count=sizeof(probes)/sizeof(probes[0]);
    std::vector<unsigned> order;
    for(unsigned i=0;i<2*count;i++) order.push_back(i);
    std::mt19937 rng(0x64726169);
    uint4 *out, h[128];
    CHECK(hipMalloc(&out,sizeof h));
    FILE *f=fopen(argv[1],"wx");
    if(!f) return 1;
    for(unsigned rep=0;rep<samples;++rep) {
        std::shuffle(order.begin(),order.end(),rng);
        for(unsigned slot:order) {
            unsigned k=slot%count,waves=slot<count?1:4,lanes=waves*32;
            // Reject stale output even if two consecutive runs use the same case.
            unsigned nonce=1+slot+rep*(2*count);
            void *args[]={&out,&nonce};
            CHECK(hipLaunchKernel(probes[k],dim3(1),dim3(lanes),args,0,nullptr));
            CHECK(hipMemcpy(h,out,lanes*sizeof(uint4),hipMemcpyDeviceToHost));
            fprintf(f,"%u %u %u",rep,k,waves);
            for(unsigned i=0;i<lanes;i++) {
                auto a=h[i];
                if(a.y!=2 || a.z || a.w!=nonce || a.x!=h[i/32*32].x) {
                    fprintf(stderr,"rep=%u case=%u lane=%u mode=%u mismatch=%u nonce=%u\n",
                            rep,k,i,a.y,a.z,a.w);
                    return 2;
                }
                if(i%32==0) fprintf(f," %u %u %u %u",a.x,a.y,a.z,a.w);
            }
            fputc('\n',f);
        }
    }
    CHECK(hipFree(out));
    return fclose(f)!=0;
}
