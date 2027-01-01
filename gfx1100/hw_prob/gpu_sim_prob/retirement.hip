// Deliberately sample possibly pending DATA in private LDS, never a pending address.
// Neither a fresh value nor an equal timestamp proves architectural ordering.
#include <hip/hip_runtime.h>
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#define HIP(call) do { auto e=(call); if(e!=hipSuccess){fprintf(stderr,"%s\n",hipGetErrorString(e));exit(1);} }while(0)
#define DRAIN "s_waitcnt_depctr depctr_va_vdst(0)\n"
#define A0 "v_add_f32 v32, v16, v16\n"
#define A1 "v_add_f32 v40, v16, v16\n"
#define B0 "v_exp_f32 v32, v16\n"
#define B1 "v_exp_f32 v40, v16\n"
#define C0 "v_wmma_f32_16x16x16_f16 v[32:39], v[16:23], v[24:31], v[32:39]\n"
#define C1 "v_wmma_f32_16x16x16_f16 v[40:47], v[16:23], v[24:31], v[40:47]\n"
#define CASE(i,a,b,g,n,delay) case i: asm volatile( \
    "s_setreg_imm32_b32 hwreg(26,0,2), 2\ns_nop 3\n" \
    "v_lshlrev_b32 v4, 2, %4\n" \
    ".irp r,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31\nv_mov_b32 v[\\r],0x3c003c00\n.endr\n" \
    ".irp r,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47\nv_mov_b32 v[\\r],0\n.endr\n" DRAIN \
    "s_getreg_b32 %0, hwreg(29,0,20)\n" a g b \
    "s_waitcnt_depctr depctr_va_vdst(" #n ")\n" delay \
    "ds_store_2addr_b32 v4,v32,v40 offset1:32\ns_getreg_b32 %1, hwreg(29,0,20)\n" DRAIN \
    "s_waitcnt lgkmcnt(0)\nds_load_b32 %2,v4\nds_load_b32 %3,v4 offset:128\ns_waitcnt lgkmcnt(0)\n" \
    "s_setreg_imm32_b32 hwreg(26,0,2), 0\ns_nop 3\n" \
    : "=&s"(t0),"=&s"(t1),"=&v"(x),"=&v"(y) : "v"(threadIdx.x) \
    : "v4","v16","v17","v18","v19","v20","v21","v22","v23","v24","v25","v26","v27","v28","v29","v30","v31","v32","v33","v34","v35","v36","v37","v38","v39","v40","v41","v42","v43","v44","v45","v46","v47","memory"); break;
#define LIMITS(i,a,b,g,d) CASE(i,a,b,g,0,d) CASE(i+1,a,b,g,1,d) CASE(i+2,a,b,g,2,d)
#define PAIR(i,a,b) LIMITS(i,a,b,"","") LIMITS(i+3,a,b,"s_nop 3\n","") LIMITS(i+6,a,b,"s_nop 7\n","") \
 LIMITS(i+9,a,b,"","s_nop 1\n") LIMITS(i+12,a,b,"","s_nop 3\n") LIMITS(i+15,a,b,"","s_nop 5\n") LIMITS(i+18,a,b,"","s_nop 7\n") LIMITS(i+21,a,b,"","s_nop 11\n")
constexpr int cases=216;
__global__ void probe(uint4 *out,unsigned shift){
    unsigned t0,t1,x,y;
    unsigned k=(blockIdx.x+shift)%cases;
    switch(k){
        PAIR(0,A0,A1) PAIR(24,A0,B1) PAIR(48,A0,C1)
        PAIR(72,B0,A1) PAIR(96,B0,B1) PAIR(120,B0,C1)
        PAIR(144,C0,A1) PAIR(168,C0,B1) PAIR(192,C0,C1)
        default:return;
    }
    out[k*32+threadIdx.x]=make_uint4(x,y,(t1-t0)&0xfffff,k);
}
int main(){
    hipDeviceProp_t p{}; HIP(hipGetDeviceProperties(&p,0));
    if(strncmp(p.gcnArchName,"gfx1100",7)||p.warpSize!=32)return 1;
    uint4 *d,h[cases*32]; HIP(hipMalloc(&d,sizeof h));
    unsigned ticks[cases][81],counts[cases][4]={};
    for(int rep=0;rep<81;rep++){
        probe<<<cases,32,256>>>(d,rep);
        HIP(hipMemcpy(h,d,sizeof h,hipMemcpyDeviceToHost));
        for(int i=0;i<cases;i++){
            auto a=h[32*i],ref=h[32*(i-i%3)];
            if(!ref.x||!ref.y||a.w!=unsigned(i))return 2;
            ticks[i][rep]=a.z;
            for(int l=0;l<32;l++){
                auto b=h[32*i+l];
                if(b.w!=a.w||b.z!=a.z)return 3;
                counts[i][(b.x==ref.x)+2*(b.y==ref.y)]++;
            }
        }
    }
    HIP(hipFree(d));
    int delays[]={0,0,0,2,4,6,8,12};
    printf("{\"arch\":\"gfx1100\",\"device\":\"%s\",\"waves\":81,\"pipes\":[\"vector\",\"trans\",\"matrix\"],\"rows\":[\n",p.name);
    for(int i=0;i<cases;i++){
        std::sort(ticks[i],ticks[i]+81);auto c=counts[i];
        printf("%s{\"first\":%d,\"second\":%d,\"gap\":%d,\"delay\":%d,\"limit\":%d,\"median\":%u,\"neither\":%u,\"first_only\":%u,\"second_only\":%u,\"both\":%u}",i?",\n":"",i/72,i/24%3,i/3%8<3?i/3%8*4:0,delays[i/3%8],i%3,ticks[i][40],c[0],c[1],c[2],c[3]);
    }
    puts("]}");
}
