// Paired invariant-time and shader-cycle windows, gfx1100. Each TG is one wave.
#include <hip/hip_runtime.h>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <numeric>
#include <random>
#include <thread>
#include <vector>

#define HIP(x) do { auto e=(x); if(e!=hipSuccess){ \
  fprintf(stderr,"%s: %s\n",#x,hipGetErrorString(e)); exit(2);} } while(0)

using Tick = unsigned long long;
struct Reading { Tick start, end; unsigned cycles, mode, value; };

__global__ void stamp(Tick *dst) {
    Tick t;
    asm volatile("s_sendmsg_rtn_b64 %0, 0x83\n s_waitcnt lgkmcnt(0)" : "=s"(t));
    if (!threadIdx.x) *dst=t;
}

enum Family { VECTOR, LOCAL, GLOBAL };
template <Family F>
__global__ void chain(const unsigned *base, const unsigned *starts, unsigned index,
                      unsigned mask, unsigned n, Reading *out) {
    unsigned lane=threadIdx.x;
    unsigned offset=lane*4;
    if constexpr(F==GLOBAL)
        offset+=starts[(index+blockIdx.x*n)&mask]*128;
    if constexpr(F==LOCAL) {
        // Only the 32 lanes of this wave access LDS. Each lane follows itself.
        asm volatile("ds_store_b32 %0, %0\n s_waitcnt lgkmcnt(0)"::"v"(offset):"memory");
    }
    Tick start,end;
    unsigned c0,c1,mode;
    // Invariant time encloses the GFX counter interval. Keep the read overhead
    // visible. All paths execute identical looping and timestamp instructions.
#define CHAIN(BODY) asm volatile( \
        "s_waitcnt 0\n s_waitcnt_depctr 0\n" \
        "s_getreg_b32 s42, hwreg(26,0,2)\n" \
        "s_setreg_imm32_b32 hwreg(26,0,2), 2\n s_nop 3\n" \
        "s_getreg_b32 %[m], hwreg(26,0,2)\n" \
        "s_mov_b32 s43, %[n]\n" \
        "s_sendmsg_rtn_b64 %[a], 0x83\n s_waitcnt lgkmcnt(0)\n" \
        "s_getreg_b32 %[c], hwreg(29,0,20)\n" \
        ".Lnext_%=:\n .rept 32\n" BODY ".endr\n" \
        "s_sub_u32 s43, s43, 32\n s_cmp_lg_u32 s43, 0\n s_cbranch_scc1 .Lnext_%=\n" \
        "s_waitcnt_depctr depctr_va_vdst(0)\n" \
        "s_getreg_b32 %[d], hwreg(29,0,20)\n" \
        "s_sendmsg_rtn_b64 %[b], 0x83\n s_waitcnt lgkmcnt(0)\n" \
        "s_setreg_b32 hwreg(26,0,2), s42\n s_nop 3\n" \
        : [a]"=&s"(start),[b]"=&s"(end),[c]"=&s"(c0),[d]"=&s"(c1), \
          [m]"=&s"(mode),[x]"+v"(offset) : [p]"s"(base),[n]"s"(n) \
        : "s42","s43","scc","memory")
    if constexpr(F==VECTOR) CHAIN("v_add_nc_u32 %[x], 1, %[x]\n");
    if constexpr(F==LOCAL) CHAIN("ds_load_b32 %[x], %[x]\n s_waitcnt lgkmcnt(0)\n");
    if constexpr(F==GLOBAL) CHAIN("global_load_b32 %[x], %[x], %[p]\n s_waitcnt vmcnt(0)\n");
#undef CHAIN
    out[blockIdx.x*32+lane]={start,end,(c1-c0)&0xfffffu,mode,offset};
}

static Tick now() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(
        std::chrono::steady_clock::now().time_since_epoch()).count();
}

int main() {
    hipDeviceProp_t dev{};
    HIP(hipGetDeviceProperties(&dev,0));
    if(strncmp(dev.gcnArchName,"gfx1100",7) || dev.warpSize!=32) return 1;
    int khz;
    HIP(hipDeviceGetAttribute(&khz, hipDeviceAttributeWallClockRate, 0));
    Tick *clock, stamps[2], before[2], after[2];
    HIP(hipMalloc(&clock,sizeof(Tick)));
    stamp<<<1,32>>>(clock);
    HIP(hipDeviceSynchronize());
    for(unsigned i=0;i<2;i++) {
        stamp<<<1,32>>>(clock);
        HIP(hipDeviceSynchronize());
        before[i]=now();
        stamp<<<1,32>>>(clock);
        HIP(hipMemcpy(stamps+i,clock,sizeof(Tick),hipMemcpyDeviceToHost));
        after[i]=now();
        if(!i) std::this_thread::sleep_for(std::chrono::milliseconds(100));
    }
    printf("gfx1100 %d %d:%d:%d %llu %llu %llu\n",khz,dev.pciDomainID,dev.pciBusID,
           dev.pciDeviceID,stamps[1]-stamps[0],before[1]-after[0],after[1]-before[0]);
    constexpr unsigned repeats=16, max_groups=64;
    std::vector<Reading> host(repeats*32*max_groups);
    Reading *result;
    HIP(hipMalloc(&result,host.size()*sizeof(Reading)));
    std::mt19937 rng(4219);
    for (unsigned span : {0u,128u,8192u,1048576u,268435456u}) {
        Family f=span==0?VECTOR:(span==128?LOCAL:GLOBAL);
        unsigned *base=nullptr,*starts=nullptr;
        unsigned lines=std::max(1u,span/128);
        std::vector<unsigned> order(lines);
        if(f==GLOBAL) {
            std::iota(order.begin(),order.end(),0);
            std::shuffle(order.begin(),order.end(),rng);
            std::vector<unsigned> words(span/4);
            for(unsigned r=0;r<lines;r++)
                for(unsigned j=0;j<32;j++)
                    words[order[r]*32+j]=order[(r+1)%lines]*128+j*4;
            HIP(hipMalloc(&base,span));
            HIP(hipMalloc(&starts,lines*4));
            HIP(hipMemcpy(base,words.data(),span,hipMemcpyHostToDevice));
            HIP(hipMemcpy(starts,order.data(),lines*4,hipMemcpyHostToDevice));
        }
        for(unsigned groups : {1u,max_groups}) {
            // Encourage, but never presume, an idle-to-loaded clock transition.
            std::this_thread::sleep_for(std::chrono::milliseconds(200));
            unsigned unit=f==VECTOR?4096:(f==LOCAL?512:64);
            unsigned cursor=0;
            auto dispatch=[&](unsigned n,Reading *slot) {
                auto fn=f==VECTOR?chain<VECTOR>:(f==LOCAL?chain<LOCAL>:chain<GLOBAL>);
                fn<<<groups,32,128>>>(base,starts,cursor,lines-1,n,slot);
                HIP(hipGetLastError());
                cursor=(cursor+n*groups)&(lines-1);
            };
            for(unsigned phase=0;phase<2;phase++) {
                unsigned warm=0;
                auto begin=now();
                if(phase) do {
                    for(int i=0;i<32;i++) dispatch(unit,result);
                    HIP(hipDeviceSynchronize());
                    warm+=32;
                } while(now()-begin<100000000);
                Tick warm_ns=now()-begin;
                unsigned first=cursor;
                // Interleave the two chain lengths in balanced ABBA order.
                for(unsigned r=0;r<repeats;r++)
                    dispatch(unit*(1+((r^(r>>1))&1)),result+r*groups*32);
                HIP(hipMemcpy(host.data(),result,repeats*32*groups*sizeof(Reading),hipMemcpyDeviceToHost));
                for(unsigned r=0;r<repeats;r++) {
                    unsigned n=unit*(1+((r^(r>>1))&1));
                    for(unsigned w=0;w<groups;w++) for(unsigned j=0;j<32;j++) {
                        unsigned expected=j*4;
                        if(f==VECTOR) expected+=n;
                        if(f==GLOBAL) expected+=order[(first+(w+1)*n)&(lines-1)]*128;
                        const auto &a=host[(r*groups+w)*32+j];
                        if(a.value!=expected || a.mode!=2 || a.end<=a.start) {
                            fprintf(stderr,"bad sample span=%u group=%u lane=%u mode=%u result=%u expected=%u\n",
                                    span,w,j,a.mode,a.value,expected);
                            return 2;
                        }
                    }
                    const auto &a=host[r*groups*32];
                    printf("%u %u %u %u %u %llu %u %llu\n",span,groups,phase,n,warm,warm_ns,a.cycles,a.end-a.start);
                    first=(first+n*groups)&(lines-1);
                }
            }
        }
        if(base) { HIP(hipFree(base)); HIP(hipFree(starts)); }
    }
    HIP(hipFree(result));
    HIP(hipFree(clock));
}
