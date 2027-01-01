#include <hip/hip_runtime.h>
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <random>
#include <vector>
#include "exposure.inc"

#define CHECK(call) do { auto e=(call); if(e!=hipSuccess){ \
    fprintf(stderr,"%s: %s\n",#call,hipGetErrorString(e));return 1;} } while(0)

constexpr unsigned words=1024, slots=65536;
__global__ void fill(unsigned *data) {
    unsigned idx=blockIdx.x*blockDim.x+threadIdx.x;
    data[idx]=(idx/words)%2 ? 0x40800000u : 0u;
}
int main(int argc,char **argv) {
    hipDeviceProp_t dev{};
    CHECK(hipGetDeviceProperties(&dev,0));
    if(argc!=2 || strncmp(dev.gcnArchName,"gfx1100",7) || dev.warpSize!=32) return 1;
    constexpr unsigned count=sizeof(probes)/sizeof(probes[0]);
    constexpr unsigned nw=sizeof(waves)/sizeof(waves[0]);
    std::vector<unsigned> order,pages[2];
    for(unsigned i=0;i<count*2*nw;i++)
        if(!(i%2) || is_global[i/(2*nw)]) order.push_back(i);
    std::mt19937 rng(0x72656164);
    for(unsigned i=2;i<slots;i++) pages[i%2].push_back(i);
    for(auto& pool:pages) std::shuffle(pool.begin(),pool.end(),rng);
    uint4 *out,h[256];
    unsigned *data;
    CHECK(hipMalloc(&out,sizeof h));
    CHECK(hipMalloc(&data,slots*words*sizeof(unsigned)));
    fill<<<slots*words/256,256>>>(data);
    CHECK(hipGetLastError());
    CHECK(hipDeviceSynchronize());
    FILE *f=fopen(argv[1],"wx");
    if(!f) return 1;
    for(unsigned rep=0;rep<samples;rep++) {
        std::shuffle(order.begin(),order.end(),rng);
        for(unsigned i:order) {
            unsigned k=i/(2*nw),w=waves[(i/2)%nw],rotate=i%2;
            unsigned nonce=1+i+rep*count*2*nw;
            unsigned page=rep%2;
            if(rotate) {
                auto& pool=pages[rep%2];
                if(pool.empty()) return 1;
                page=pool.back();
                pool.pop_back();
            }
            unsigned alternate=page%2;
            auto ptr=data+page*words;
            auto prime=data+(alternate^rotate)*words;
            void *args[]={&out,&nonce,&ptr,&prime,&alternate};
            CHECK(hipLaunchKernel(probes[k],dim3(1),dim3(w*32),args,4096,nullptr));
            CHECK(hipMemcpy(h,out,w*32*sizeof(uint4),hipMemcpyDeviceToHost));
            fprintf(f,"%u %u %u %u %u",rep,k,w,rotate,page);
            for(unsigned lane=0;lane<w*32;lane++) {
                auto a=h[lane];
                if(a.y!=2 || a.z || a.w!=nonce || a.x!=h[lane/32*32].x) {
                    fprintf(stderr,"rep=%u case=%u wavecount=%u page=%u lane=%u mode=%u mismatch=%u nonce=%u\n",
                            rep,k,w,page,lane,a.y,a.z,a.w);
                    return 2;
                }
                if(lane%32==0) fprintf(f," %u %u %u %u",a.x,a.y,a.z,a.w);
            }
            fputc('\n',f);
        }
    }
    CHECK(hipFree(out));
    CHECK(hipFree(data));
    return fclose(f)!=0;
}
