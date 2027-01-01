#include <hip/hip_runtime.h>
#include <cstring>
#include <cstdio>
#include <vector>
#include "loops.inc"
#define OK(x) do { if ((x)!=hipSuccess) return 2; } while(0)
int main(){
    hipDeviceProp_t p{};
    OK(hipGetDeviceProperties(&p,0));
    if (strncmp(p.gcnArchName,"gfx1100",7) || p.multiProcessorCount!=48 || p.warpSize!=32)
        return 3;
    char bdf[32]={};
    OK(hipDeviceGetPCIBusId(bdf,32,0));
    printf("gfx1100 %s %d %d\n",bdf,waves,cases);
    std::vector<unsigned> host(2*cases*48*waves);
    unsigned *dev=nullptr;
    OK(hipMalloc(&dev,host.size()*sizeof(unsigned)));
    for(unsigned rep=0;rep<7;++rep){
        // Alternate direction. Each count is for one 16-instruction loop.
        for(unsigned j=0;j<5;++j){
            unsigned n=4u<<(rep%2 ? 4-j : j);
            OK(hipMemset(dev,0xff,host.size()*sizeof(unsigned)));
            mixed_loop<<<48,32*waves,65536>>>(dev,nullptr,n);
            OK(hipGetLastError());
            OK(hipMemcpy(host.data(),dev,host.size()*sizeof(unsigned),hipMemcpyDeviceToHost));
            printf("%u %u",n*16,rep);
            for(auto x:host) printf(" %u",x);
            puts("");
        }
    }
    OK(hipFree(dev));
}
