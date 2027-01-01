// Test evaluator only. Two pointers, one 128-thread workgroup per tile.
#include <hip/hip_runtime.h>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>
#include <fstream>
#include <stdexcept>
#include <openssl/sha.h>
#define CHECK(expr) do { auto rc=(expr); if(rc!=hipSuccess) throw std::runtime_error(hipGetErrorString(rc)); } while(false)

int main(int argc, char **argv) try {
    if (argc!=6) return 2;
    std::string mode=argv[1], symbol=argv[3];
    int repeats=std::stoi(argv[4]), device=std::stoi(argv[5]);
    CHECK(hipSetDevice(device));
    hipDeviceProp_t prop{};
    CHECK(hipGetDeviceProperties(&prop,device));
    if(std::string(prop.gcnArchName).substr(0,7)!="gfx1100") return 3;
    std::ifstream file(argv[2],std::ios::binary);
    std::vector<char> bytes((std::istreambuf_iterator<char>(file)),{});
    if(bytes.empty()) return 4;
    unsigned char hash[SHA256_DIGEST_LENGTH];
    SHA256(reinterpret_cast<unsigned char*>(bytes.data()),bytes.size(),hash);
    hipModule_t mod;
    hipFunction_t fn;
    CHECK(hipModuleLoadData(&mod,bytes.data()));
    CHECK(hipModuleGetFunction(&fn,mod,symbol.c_str()));
    constexpr int blocks=1024, n=blocks*128;
    std::vector<uint32_t> in(n), out(n+128);
    for(int i=0;i<n;i++) in[i]=(i*37u+(i>>3)+5)%1021;
    uint32_t *a,*b;
    CHECK(hipMalloc(&a,n*4));
    CHECK(hipMalloc(&b,(n+128)*4));
    CHECK(hipMemcpy(a,in.data(),4*n,hipMemcpyHostToDevice));
    CHECK(hipMemset(b,0xff,(n+128)*4));
    void *args[]={&a,&b};
    auto launch=[&](){CHECK(hipModuleLaunchKernel(fn,blocks,1,1,128,1,1,0,nullptr,args,nullptr));};
    float ms=0;
    if(mode=="verify"){
        launch();
        CHECK(hipMemcpy(out.data(),b,4*(n+128),hipMemcpyDeviceToHost));
        for(int i=0;i<n+128;i++){
            uint32_t ref=0xffffffff;
            if(i<n){
                int t=i%128;
                ref=in[i];
                if(symbol=="vector_add") ref+=11+t;
                else if(symbol=="lds_transpose") ref=in[i-t+(t%16)*8+t/16];
                else if(symbol=="reduction"){
                    ref=0;
                    for(int j=0;j<32;j++)ref+=in[i-i%32+j];
                } else if(symbol=="wmma_basic") ref+=0x41800000;
                else if(symbol=="wmma_pipeline") ref+=0x42800000;
                else if(symbol!="vector_copy") return 5;
            }
            if(out[i]!=ref){
                fprintf(stderr,"mismatch %d got %u expected %u\n",i,out[i],ref);
                return 6;
            }
        }
    }else if(mode=="trace"){
        for(int i=0;i<3;i++)launch();
        CHECK(hipDeviceSynchronize());
    }else if(mode=="bench"){
        hipEvent_t start,end;
        CHECK(hipEventCreate(&start)); CHECK(hipEventCreate(&end));
        for(int i=0;i<512;i++)launch();
        CHECK(hipDeviceSynchronize());
        CHECK(hipEventRecord(start));
        for(int i=0;i<repeats;i++)launch();
        CHECK(hipEventRecord(end)); CHECK(hipEventSynchronize(end));
        CHECK(hipEventElapsedTime(&ms,start,end));
        CHECK(hipEventDestroy(start)); CHECK(hipEventDestroy(end));
    }else return 7;
    CHECK(hipFree(a)); CHECK(hipFree(b)); CHECK(hipModuleUnload(mod));
    printf("{\"co_sha256\":\"");
    for(auto h:hash)printf("%02x",h);
    printf("\",\"device\":%d,\"target\":\"%s\",\"symbol\":\"%s\",\"mode\":\"%s\",\"verified\":%d,\"latency_us\":%.9g}\n",
           device,prop.gcnArchName,symbol.c_str(),mode.c_str(),mode=="verify"?n:0,ms*1000/repeats);
    return 0;
}catch(std::exception &ex){fprintf(stderr,"%s\n",ex.what());return 1;}
