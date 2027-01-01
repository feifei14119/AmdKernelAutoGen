#include <fstream>
#include <string>
#include <hip/hip_runtime.h>
#include <hipblas/hipblas.h>
#include <rocwmma/rocwmma.hpp>
#include <vector>
#include <cstdio>
#include <unistd.h>
#define CHECK(x) do { if ((x)!=0) {fprintf(stderr,"failed %s\n",#x);exit(1);} } while(0)
constexpr int M=BENCH_M,N=BENCH_N,K=BENCH_K,R=BENCH_RING;
using H=rocwmma::float16_t;
__global__ void simple(H*a,H*b,float*c){
 using namespace rocwmma;
 int m=blockIdx.y*32+threadIdx.y*16,n=blockIdx.x*32+threadIdx.x/32*16;
 fragment<matrix_a,16,16,16,H,row_major> A;
 fragment<matrix_b,16,16,16,H,col_major> B;
 fragment<accumulator,16,16,16,float> C;
 fill_fragment(C,0.f);
 for(int k=0;k<K;k+=16){
  load_matrix_sync(A,a+m*K+k,K);
  load_matrix_sync(B,b+n*K+k,K);
  mma_sync(C,A,B,C);
 }
 store_matrix_sync(c+m*N+n,C,N,mem_row_major);
}
int main(int argc,char**argv){
 hipDeviceProp_t props{}; CHECK(hipGetDeviceProperties(&props,0));
 if(std::string(props.gcnArchName).substr(0,7)!="gfx1100")return 3;
 std::ofstream(argv[3]) << props.name << " · HIP " << HIP_VERSION_MAJOR << "." << HIP_VERSION_MINOR;
 hipModule_t mod; hipFunction_t fn;
 CHECK(hipModuleLoad(&mod,argv[1]));
 CHECK(hipModuleGetFunction(&fn,mod,argv[2]));
 hipStream_t s; CHECK(hipStreamCreate(&s));
 hipblasHandle_t h; CHECK(hipblasCreate(&h)); CHECK(hipblasSetStream(h,s));
 H *a,*b; float*c;
 CHECK(hipMalloc(&a,R*M*K*sizeof(H))); CHECK(hipMalloc(&b,R*N*K*sizeof(H)));
 CHECK(hipMalloc(&c,R*M*N*sizeof(float)));
 std::vector<H> x(M*K),y(N*K);
 for(auto &v:x)v=(rand()%17-8)/8.f;
 for(auto &v:y)v=(rand()%17-8)/8.f;
 CHECK(hipMemcpy(a,x.data(),M*K*sizeof(H),hipMemcpyHostToDevice));
 CHECK(hipMemcpy(b,y.data(),N*K*sizeof(H),hipMemcpyHostToDevice));
 auto reset=[&]{
 for(int i=1;i<R;i++){
 CHECK(hipMemcpyAsync(a+i*M*K,a,M*K*sizeof(H),hipMemcpyDeviceToDevice,s));
 CHECK(hipMemcpyAsync(b+i*N*K,b,N*K*sizeof(H),hipMemcpyDeviceToDevice,s));
 }};
 reset();
 std::vector<float> ref(M*N),out(M*N);
 for(int i=0;i<M;i++)for(int j=0;j<N;j++)for(int k=0;k<K;k++)
 ref[i*N+j]+=float(x[i*K+k])*float(y[j*K+k]);
 hipGraphExec_t g[3];
 for(int t=0;t<3;t++){
 auto run=[&](int i){
 H *u=a+i*M*K,*v=b+i*N*K;float*w=c+i*M*N;
 int m=M,n=N,k=K;float one=1,zero=0;
 void*args[]={&u,&v,&w,&m,&n,&k,&k,&k,&n};
 if(!t)CHECK(hipModuleLaunchKernel(fn,48,1,1,128,1,1,0,s,args,nullptr));
 else if(t==1)CHECK(hipblasGemmEx(h,HIPBLAS_OP_T,HIPBLAS_OP_N,N,M,K,&one,v,HIP_R_16F,K,u,HIP_R_16F,K,&zero,w,HIP_R_32F,N,HIPBLAS_COMPUTE_32F,HIPBLAS_GEMM_DEFAULT));
 else simple<<<dim3(N/32,M/32),dim3(64,2),0,s>>>(u,v,w);
 };
 run(0);CHECK(hipDeviceSynchronize());
 CHECK(hipStreamBeginCapture(s,hipStreamCaptureModeGlobal));
 for(int i=0;i<R;i++)run(i);
 hipGraph_t graph;CHECK(hipStreamEndCapture(s,&graph));
 CHECK(hipGraphInstantiate(g+t,graph,nullptr,nullptr,0));
 CHECK(hipMemset(c,255,R*M*N*sizeof(float)));
 CHECK(hipGraphLaunch(g[t],s));CHECK(hipStreamSynchronize(s));
 for(int i:{0,R-1}){
 CHECK(hipMemcpy(out.data(),c+i*M*N,M*N*sizeof(float),hipMemcpyDeviceToHost));
 float err=0;for(int z=0;z<M*N;z++){float d=fabsf(out[z]-ref[z]);if(!(d<=0.001f)){fprintf(stderr,"wrong %d %d %a %a\n",t,z,out[z],ref[z]);return 2;}err=fmaxf(err,d);}fprintf(stderr,"arm %d max error %g\n",t,err);
 }}
 hipEvent_t p,q;CHECK(hipEventCreate(&p));CHECK(hipEventCreate(&q));
 puts("round,arm,us");
 for(int r=0;r<12;r++)for(int j=0;j<3;j++){
 int t=(j+r)%3;
 usleep(5000);reset();
 for(int w=0;w<BENCH_WARM;w+=R) CHECK(hipGraphLaunch(g[t],s));
 CHECK(hipEventRecord(p,s));
 CHECK(hipGraphLaunch(g[t],s));CHECK(hipEventRecord(q,s));CHECK(hipEventSynchronize(q));
 float ms;CHECK(hipEventElapsedTime(&ms,p,q));
 printf("%d,%d,%.6f\n",r,t,ms*1000/R);
 }
}
