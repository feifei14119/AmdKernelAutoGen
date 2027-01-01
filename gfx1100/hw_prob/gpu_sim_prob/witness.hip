#include <hip/hip_runtime.h>
#include <cstdio>
#include <cstring>
#include <vector>
#include "witness.inc"
#ifndef RECORD_WORDS
#define RECORD_WORDS 32
#endif

#define CHECK(call) do { auto e=(call); if (e!=hipSuccess) { \
    fprintf(stderr,"%s: %s\n",#call,hipGetErrorString(e)); return 1; } } while(0)

int main(int argc,char **argv) {
    if (!audited || argc!=2 || strcmp(argv[1],"--gpu")) return 1;
    hipDeviceProp_t dev{};
    CHECK(hipGetDeviceProperties(&dev,0));
    if (strncmp(dev.gcnArchName,"gfx1100",7) || dev.warpSize!=32) return 1;
    hipModule_t module;
    CHECK(hipModuleLoad(&module,"probe.co"));
    std::vector<hipFunction_t> handles(count);
    for (unsigned k=0;k<count;k++) {
        char name[64];
        snprintf(name,sizeof(name),"probe%u",k);
        CHECK(hipModuleGetFunction(&handles[k],module,name));
    }
    unsigned *out,*input;
    constexpr size_t src_bytes=threads*8*sizeof(unsigned);
    constexpr size_t dst_bytes=threads*RECORD_WORDS*sizeof(unsigned);
    CHECK(hipMalloc(&out,dst_bytes));
    CHECK(hipMalloc(&input,src_bytes));
    std::vector<unsigned> src(threads*8),dst(threads*RECORD_WORDS);
    void *args[]={&out,&input};
    FILE *f=fopen("input.bin","rb"),*g=fopen("output.bin","wbx");
    if (!f || !g) return 1;
    for (unsigned rep=0;rep<samples;rep++) {
        if (fread(src.data(),1,src_bytes,f)!=src_bytes) return 1;
        CHECK(hipMemcpy(input,src.data(),src_bytes,hipMemcpyHostToDevice));
        for (unsigned idx=0;idx<count;idx++) {
            auto k=order[rep][idx];
            if (k>=count) return 1;
            CHECK(hipMemset(out,0xa5,dst_bytes));
            CHECK(hipModuleLaunchKernel(handles[k],1,1,1,threads,1,1,0,nullptr,args,nullptr));
            CHECK(hipMemcpy(dst.data(),out,dst_bytes,hipMemcpyDeviceToHost));
            if (fwrite(dst.data(),1,dst_bytes,g)!=dst_bytes) return 1;
        }
    }
    CHECK(hipModuleUnload(module));
    CHECK(hipFree(input));
    CHECK(hipFree(out));
    return fclose(f) || fclose(g);
}
