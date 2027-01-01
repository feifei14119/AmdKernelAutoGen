// A quartet uses the same operand data. Only the unmeasured nonce varies.
#include <hip/hip_runtime.h>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <vector>
#define CHECK(call) do { auto err=(call); if (err!=hipSuccess) { \
    fprintf(stderr,"%s: %s\n",#call,hipGetErrorString(err)); return 1; } } while(0)

struct Record {
    unsigned data, nonce, bad, lane, start, end, before, after;
};
static_assert(sizeof(Record)==32);
int main(int argc, char **argv) {
    if (argc!=2 || strcmp(argv[1],"--gpu")) return 1;
    FILE *f=fopen("order","r"),*g=fopen("ticks","wx");
    unsigned count,waves,samples;
    if (!f || !g || fscanf(f,"%u %u %u",&count,&waves,&samples)!=3 ||
        !count || count>512 || waves<1 || waves>8 || !samples || samples>256) return 1;
    unsigned lanes=waves*32;
    hipDeviceProp_t dev{};
    CHECK(hipGetDeviceProperties(&dev,0));
    if (strncmp(dev.gcnArchName,"gfx1100",7) || dev.warpSize!=32) return 1;
    fprintf(stderr,"%s %s waves=%u count=%u samples=%u\n",
            dev.name,dev.gcnArchName,waves,count,samples);
    hipModule_t module;
    CHECK(hipModuleLoad(&module,"probe.co"));
    std::vector<hipFunction_t> handles(count);
    for (unsigned k=0;k<count;k++) {
        char name[32];
        snprintf(name,sizeof(name),"probe%u",k);
        CHECK(hipModuleGetFunction(&handles[k],module,name));
    }
    std::vector<Record> dst(lanes);
    std::vector<uint2> src(lanes);
    uint2 *input;
    Record *out;
    const auto inbytes=lanes*sizeof(uint2),outbytes=lanes*sizeof(Record);
    CHECK(hipMalloc(&input,inbytes));
    CHECK(hipMalloc(&out,outbytes));
    void *args[]={&out,&input};
    hipEvent_t begin,end;
    CHECK(hipEventCreate(&begin));
    CHECK(hipEventCreate(&end));
    for (unsigned rep=0;rep<samples;rep++) {
        for (unsigned idx=0;idx<count;idx++) {
            unsigned k;
            if (fscanf(f,"%u",&k)!=1 || k>=count) return 1;
            unsigned nonce=1+rep*count+k;
            for (unsigned i=0;i<lanes;i++)
                src[i]=make_uint2(0x35a00000u|(rep<<8)|i,nonce);
            CHECK(hipMemcpy(input,src.data(),inbytes,hipMemcpyHostToDevice));
            CHECK(hipMemset(out,0xa5,outbytes));
            CHECK(hipEventRecord(begin,nullptr));
            CHECK(hipModuleLaunchKernel(handles[k],1,1,1,lanes,1,1,0,nullptr,args,nullptr));
            CHECK(hipEventRecord(end,nullptr));
            CHECK(hipMemcpy(dst.data(),out,outbytes,hipMemcpyDeviceToHost));
            float ms=0;
            CHECK(hipEventElapsedTime(&ms,begin,end));
            if (!std::isfinite(ms) || ms<=0 || ms>=0.25f) {
                fprintf(stderr,"invalid envelope rep=%u k=%u ms=%g\n",rep,k,ms);return 2;
            }
            unsigned ns=unsigned(std::ceil(ms*1.0e6));
            fprintf(g,"%u %u %u",rep,k,ns);
            for (unsigned i=0;i<lanes;i++) {
                const auto &r=dst[i], &a=dst[i/32*32];
                if (r.data!=src[i].x || r.nonce!=nonce || r.bad || r.lane!=i ||
                    r.before!=2 || r.after!=2 || r.start!=a.start || r.end!=a.end) {
                    fprintf(stderr,"readback rep=%u case=%u lane=%u mismatch=%u mode=%u,%u\n",
                            rep,k,i,r.bad,r.before,r.after);
                    return 3;
                }
                if (!(i%32)) fprintf(g," %u %u %u %u %u %u %u %u",
                    r.data,r.nonce,r.bad,r.lane,r.start,r.end,r.before,r.after);
            }
            fputc('\n',g);
        }
    }
    CHECK(hipEventDestroy(end));
    CHECK(hipEventDestroy(begin));
    CHECK(hipModuleUnload(module));
    CHECK(hipFree(input));
    CHECK(hipFree(out));
    return fclose(f) || fclose(g);
}
