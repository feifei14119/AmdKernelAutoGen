// Bounded WAR diagnostic. Only data is raced. All LDS addresses are private and ready.
#include <hip/hip_runtime.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#define HIP(x) do { auto err=(x); if(err!=hipSuccess){fprintf(stderr,"%s\n",hipGetErrorString(err)); exit(1);} } while(0)
#define DRAIN "s_waitcnt_depctr depctr_va_vdst(0)\n"
#define INIT ".irp r,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31\nv_mov_b32 v[\\r],0x3c003c00\n.endr\n" \
 ".irp r,32,33,34,35,36,37,38,39,48\nv_mov_b32 v[\\r],0x3f800000\n.endr\n"
#define MAT "v_wmma_f32_16x16x16_f16 v[40:47],v[16:23],v[24:31],v[32:39]\n"
#define VEC "v_add_nc_u32 v40,v48,v48\n"
#define TRANS "v_rcp_f32 v40,v48\n"
#define INDEPENDENT "v_wmma_f32_16x16x16_f16 v[56:63],v[64:71],v[72:79],v[80:87]\n"
#define RUN(i,op,read,delay,wait) case i: asm volatile( \
 "s_setreg_imm32_b32 hwreg(26,0,2), 2\ns_nop 3\n" \
 "v_lshlrev_b32 v4,4,%4\n" \
 ".irp r,8,9,10,11,64,65,66,67,68,69,70,71,72,73,74,75,76,77,78,79,80,81,82,83,84,85,86,87\nv_mov_b32 v[\\r],0\n.endr\n" \
 INIT DRAIN "ds_store_b128 v4,v[8:11]\ns_waitcnt lgkmcnt(0)\n" \
 "s_getreg_b32 %0,hwreg(29,0,20)\n" op delay wait read "\ns_getreg_b32 %1,hwreg(29,0,20)\n" DRAIN \
 "s_waitcnt lgkmcnt(0)\nv_mov_b32 %2,v40\nv_mov_b32 %3,0\n.irp r,41,42,43,44,45,46,47\nv_xor_b32 v8,v40,v[\\r]\nv_or_b32 %3,%3,v8\n.endr\n" DRAIN \
 "s_setreg_imm32_b32 hwreg(26,0,2),0\ns_nop 3\n" \
 : "=&s"(t0),"=&s"(t1),"=&v"(x),"=&v"(y):"v"(threadIdx.x): CLOBBERS,"memory");break;
#define LIMIT(i,op,read,g) RUN(i,op,read,g,DRAIN) RUN(i+1,op,read,g,"s_waitcnt_depctr depctr_va_vdst(1)\n") RUN(i+2,op,read,g,"")
#define SWEEP(i,op,read) LIMIT(i,op,read,"") LIMIT(i+3,op,read,"s_nop 3\n") LIMIT(i+6,op,read,"s_nop 7\n") LIMIT(i+9,op,read,"s_nop 15\n") LIMIT(i+12,op,read,INDEPENDENT)
#define CLOBBERS "v4","v8","v9","v10","v11","v16","v17","v18","v19","v20","v21","v22","v23","v24","v25","v26","v27","v28","v29","v30","v31","v32","v33","v34","v35","v36","v37","v38","v39","v40","v41","v42","v43","v44","v45","v46","v47","v48","v56","v57","v58","v59","v60","v61","v62","v63","v64","v65","v66","v67","v68","v69","v70","v71","v72","v73","v74","v75","v76","v77","v78","v79","v80","v81","v82","v83","v84","v85","v86","v87"
constexpr int cases=14*15, reps=41;
__global__ void probe(uint4* out,unsigned shift){
 unsigned k=(blockIdx.x+shift)%cases,t0,t1,x,y;
 switch(k){
 SWEEP(0,MAT,"ds_load_b32 v16,v4")
 SWEEP(15,MAT,"ds_load_b128 v[16:19],v4")
 SWEEP(30,MAT,"ds_load_b32 v20,v4")
 SWEEP(45,MAT,"ds_load_b128 v[20:23],v4")
 SWEEP(60,MAT,"ds_load_b32 v24,v4")
 SWEEP(75,MAT,"ds_load_b128 v[24:27],v4")
 SWEEP(90,MAT,"ds_load_b32 v28,v4")
 SWEEP(105,MAT,"ds_load_b128 v[28:31],v4")
 SWEEP(120,MAT,"ds_load_b32 v32,v4")
 SWEEP(135,MAT,"ds_load_b128 v[32:35],v4")
 SWEEP(150,MAT,"ds_load_b32 v36,v4")
 SWEEP(165,MAT,"ds_load_b128 v[36:39],v4")
 SWEEP(180,VEC,"ds_load_b32 v48,v4")
 SWEEP(195,TRANS,"ds_load_b32 v48,v4")
 default:return;
 }
 out[k*blockDim.x+threadIdx.x]=make_uint4(x,y,(t1-t0)&0xfffff,k);
}
int main(){
 hipDeviceProp_t p{}; HIP(hipGetDeviceProperties(&p,0));
 if(strncmp(p.gcnArchName,"gfx1100",7)||p.warpSize!=32)return 1;
 uint4 *d; static uint4 h[cases*128]; HIP(hipMalloc(&d,sizeof h));
 printf("{\"arch\":\"gfx1100\",\"device\":\"%s\",\"reps\":%d,\"rows\":[\n",p.name,reps);
 const char* names[]={"matrix_A_low","matrix_A_high","matrix_B_low","matrix_B_high","matrix_C_low","matrix_C_high","vector","trans"};
 for(unsigned waves:{1u,4u}){
  unsigned lanes=waves*32;
  unsigned ticks[cases][reps*4],bad[cases]={};
  for(unsigned rep=0;rep<reps;rep++){
   probe<<<cases,lanes,lanes*16>>>(d,rep);
   HIP(hipGetLastError()); HIP(hipMemcpy(h,d,cases*lanes*sizeof(uint4),hipMemcpyDeviceToHost));
   for(unsigned i=0;i<cases;i++)for(unsigned l=0;l<lanes;l++){
    auto a=h[i*lanes+l];
    if(a.w!=i||a.z!=h[i*lanes+l/32*32].z)return 2;
    if(!(l%32))ticks[i][rep*waves+l/32]=a.z;
    bool wrong=i<180?(a.x!=0x41880000||a.y!=0):a.x!=(i<195?0x7f000000:0x3f800000);
    if(wrong&&i%3==0){fprintf(stderr,"drained control failed %u %x %x\n",i,a.x,a.y);return 3;}
    bad[i]+=wrong;
   }
  }
  for(unsigned i=0;i<cases;i++){
   unsigned g=i/15, delays[]={0,4,8,16,0};
   std::sort(ticks[i],ticks[i]+reps*waves);
   printf("%s{\"waves\":%u,\"source\":\"%s\",\"bits\":%u,\"gap\":%u,\"younger_matrix\":%u,\"limit\":%d,\"median\":%u,\"bad_lanes\":%u}",waves==1&&!i?"":",\n",waves,names[g<12?g/2:g-6],g<12&&g%2?128:32,delays[i/3%5],i/3%5==4,i%3==2?-1:int(i%3),ticks[i][reps*waves/2],bad[i]);
  }
 }
 puts("]}");HIP(hipFree(d));
}
