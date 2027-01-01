#include <hip/hip_runtime.h>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <thread>
#include <vector>

#define CHECK(expr) do { auto status=(expr); if (status!=hipSuccess) { \
    fprintf(stderr,"%s: %s\n",#expr,hipGetErrorString(status)); return 1; } } while(0)

// A private slot per dispatch retains every lane, including failed waves.
// Decode only after the complete batch. No inter-dispatch polling.
int main(int argc,char **argv) {
    if(argc!=3 || strcmp(argv[1],"--gpu")) return 1;
    int delta=!strcmp(argv[2],"outside") ? 1024 : !strcmp(argv[2],"unaligned") ? 4 : 0;
    hipDeviceProp_t device{};
    CHECK(hipGetDeviceProperties(&device,0));
    if(strncmp(device.gcnArchName,"gfx1100",7) || device.warpSize!=32) return 1;
    hipModule_t module;
    CHECK(hipModuleLoad(&module,"probe.co"));
    hipFunction_t kernel[2];
    CHECK(hipModuleGetFunction(&kernel[0],module,"probe0"));
    CHECK(hipModuleGetFunction(&kernel[1],module,"probe1"));
    constexpr unsigned groups=64, lanes=64, slots=256, stride=groups*lanes;
    uint4 *input,*out;
    CHECK(hipMalloc(&input,lanes*sizeof(uint4)));
    CHECK(hipMalloc(&out,slots*stride*sizeof(uint4)));
    if((uintptr_t(input)>>48) || (uintptr_t(out)>>48)) return 1;
    std::vector<uint4> data(lanes), dst(slots*stride);
    for(unsigned i=0;i<lanes;i++) data[i]=make_uint4(i+1,0,0,0);
    for(unsigned batch=0;batch<(delta ? 1u : 32u);batch++) {
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
        CHECK(hipMemcpy(input,data.data(),lanes*sizeof(uint4),hipMemcpyHostToDevice));
        CHECK(hipMemset(out,0xa5,dst.size()*sizeof(uint4)));
        for(unsigned slot=0;slot<slots;slot++) {
            uint4 *ptr=out+slot*stride;
            void *args[]={&ptr,&input};
            CHECK(hipModuleLaunchKernel(kernel[(slot+batch)%2],groups,1,1,lanes,1,1,0,nullptr,args,nullptr));
        }
        CHECK(hipMemcpy(dst.data(),out,dst.size()*sizeof(uint4),hipMemcpyDeviceToHost));
        for(unsigned idx=0;idx<dst.size();idx++) {
            unsigned slot=idx/stride,lane=idx%lanes,mode=2*((slot+batch)%2);
            unsigned offset=lane*16+(lane>=32?delta:0);
            unsigned oob=offset>=1024;
            auto r=dst[idx];
            bool bad=r.x!=offset || r.y!=mode || r.z!=oob || r.w!=(oob?0:lane+1);
            if(bad || (slot<2 && idx%stride==32)) {
                printf("batch=%u slot=%u group=%u tid=%u expected_mode=%u addr=%u mode=%u oob=%u value=%u unexpected=%d\n",
                       batch,slot,idx%stride/lanes,lane,mode,r.x,r.y,r.z,r.w,bad);
                fflush(stdout);
            }
            if(bad) return 2;
        }
    }
    CHECK(hipFree(input));
    CHECK(hipFree(out));
    CHECK(hipModuleUnload(module));
}
