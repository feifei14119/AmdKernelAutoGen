// Mode 1 is only read back between scalar drains. Never run a workload in it.
#include <hip/hip_runtime.h>
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#define HIP(call) do { auto e = (call); if (e != hipSuccess) { \
    fprintf(stderr,"%s\n",hipGetErrorString(e)); exit(1); } } while(0)

#define GET_MODE(r) "s_getreg_b32 " r ", hwreg(26,0,2)\n"
#define SET_MODE(n) "s_setreg_imm32_b32 hwreg(26,0,2), " #n "\ns_nop 3\n"
#define DRAIN "s_waitcnt_depctr depctr_va_vdst(0)\n"
#define ALL "s_waitcnt_depctr 0\n"

__global__ void readback(unsigned *out) {
    unsigned a,b,c,d;
    asm volatile(GET_MODE("%0") ALL SET_MODE(2) GET_MODE("%1")
                 ALL SET_MODE(1) GET_MODE("%2") ALL SET_MODE(0) GET_MODE("%3")
                 : "=&s"(a),"=&s"(b),"=&s"(c),"=&s"(d) :: "memory");
    out[threadIdx.x] = a | b<<2 | c<<4 | d<<6;
}

// One wave. A DS read has no register overlap with the preceding ALU.
// Each packet starts with a drained LDS return queue.
#define MATRIX "v_wmma_f32_16x16x16_f16 v[32:39], v[16:23], v[24:31], v[32:39]\n"
#define VECTOR "v_add_f32 v32, v16, v17\n"
#define TRANS "v_exp_f32 v32, v16\n"
#define LDS "ds_load_b32 v8, v4\ns_waitcnt lgkmcnt(0)\n"
#define BODY(mode, alu, fence, mem) \
    asm volatile(SET_MODE(mode) GET_MODE("%2") \
                 "v_lshlrev_b32 v4, 2, %3\n" \
                 ".irp r,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39\n" \
                 "v_mov_b32 v[\\r], 0\n.endr\n" DRAIN \
                 "ds_store_b32 v4, v16\ns_waitcnt lgkmcnt(0)\n" \
                 "s_getreg_b32 %0, hwreg(29,0,20)\n.rept 64\n" \
                 alu fence mem ".endr\n" \
                 DRAIN "s_getreg_b32 %1, hwreg(29,0,20)\n" SET_MODE(0) \
                 : "=&s"(start), "=&s"(end), "=&s"(actual) : "v"(threadIdx.x) \
                 : "v4","v8","v16","v17","v18","v19","v20","v21","v22","v23", \
                   "v24","v25","v26","v27","v28","v29","v30","v31","v32","v33", \
                   "v34","v35","v36","v37","v38","v39","memory")
#define ROW(i, op) case i: BODY(0,op,"",LDS); break; case i+1: BODY(2,op,"",LDS); break; case i+2: BODY(2,op,DRAIN,LDS); break;
__global__ void packet(unsigned *out, unsigned kind) {
    unsigned start,end,actual;
    switch(kind) {
        ROW(0,VECTOR)
        ROW(3,TRANS)
        ROW(6,MATRIX)
        ROW(9,VECTOR VECTOR VECTOR VECTOR)
        ROW(12,TRANS TRANS TRANS TRANS)
        ROW(15,MATRIX MATRIX MATRIX MATRIX)
        case 18: BODY(2,VECTOR,DRAIN,""); break;
        case 19: BODY(2,TRANS,DRAIN,""); break;
        case 20: BODY(2,MATRIX,DRAIN,""); break;
#define PART(i, op, n) case i: BODY(2,op op op op,"s_waitcnt_depctr depctr_va_vdst(" #n ")\n",LDS); break;
#define SWEEP(i, op) PART(i,op,0) PART(i+1,op,1) PART(i+2,op,2) PART(i+3,op,3) PART(i+4,op,4)
        SWEEP(21,VECTOR)
        SWEEP(26,TRANS)
        SWEEP(31,MATRIX)
        default: return;
    }
    out[threadIdx.x]=((end-start)&0xfffff) | actual<<20;
}

int main() {
    hipDeviceProp_t p{};
    HIP(hipGetDeviceProperties(&p,0));
    if(strncmp(p.gcnArchName,"gfx1100",7) || p.warpSize!=32) return 1;
    unsigned *dev,h[128];
    HIP(hipMalloc(&dev,sizeof h));
    readback<<<1,128>>>(dev);
    HIP(hipMemcpy(h,dev,sizeof h,hipMemcpyDeviceToHost));
    for(auto value:h) if(value!=(2<<2 | 1<<4)) return 2;
    std::array<unsigned,31> samples[36];
    for(unsigned i=0;i<33;i++) for(unsigned j=0;j<36;j++){
        unsigned k=(i+j)%36;
        packet<<<1,32,128>>>(dev,k);
        HIP(hipMemcpy(h,dev,32*sizeof(unsigned),hipMemcpyDeviceToHost));
        for(int l=0;l<32;l++) if(h[l]!=h[0] || h[l]>>20 != (k<18 && k%3==0?0u:2u)) return 3;
        if(i>=2) samples[k][i-2]=h[0]&0xfffff;
    }
    HIP(hipFree(dev));
    printf("{\"arch\":\"gfx1100\",\"device\":\"%s\",\"readback\":[0,2,1,0],\"waves_checked\":4,\"packets\":64,\"columns\":[\"mode0\",\"mode2\",\"mode2_drain\"],\"sclk_per_packet\":[",p.name);
    for(int k=0;k<36;k++){
        auto &a=samples[k]; std::sort(a.begin(),a.end());
        if (k==18) printf("],\"isolated_drain_interval\":[");
        if (k==21) printf("],\"partial4_vector_trans_matrix_limits_0_to_4\":[");
        printf("%s%.5f",k && k!=18 && k!=21?",":"",a[15]/64.);
    }
    puts("],\"rows\":[\"vector_lds\",\"trans_lds\",\"matrix_lds\",\"vector4_lds\",\"trans4_lds\",\"matrix4_lds\"]}");
}
