// Runtime geometry keeps the same binary for all candidates and problems.
#include <hip/hip_runtime.h>
#include <hipblas/hipblas.h>
#include <rocwmma/rocwmma.hpp>
#include <algorithm>
#include <cmath>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <random>
#include <string>
#include <unistd.h>
#include <vector>

// The same HIP call occurs in several phases. A completed graph represents
// all slots, so report slot=-1 instead of blaming the last captured node.
struct Progress {
    const char *stage="setup";
    int arm=-1, round=-1, slot=-1, warm_graph=-1;
    void *base[3]{};
    size_t stride[3]{};
    int ring=0;

    [[noreturn]] void fail(const char *expr, int status, int line) const {
        fprintf(stderr, "%s failed (%d) fixed.cpp:%d stage=%s arm=%d round=%d slot=%d warm_graph=%d ring=%d\n",
                expr,status,line,stage,arm,round,slot,warm_graph,ring);
        if (ring) for (int j=0;j<3;++j)
            fprintf(stderr,"%c base=%p slot_bytes=%zu total_bytes=%zu\n",
                    'A'+j,base[j],stride[j],stride[j]*ring);
        std::exit(1);
    }
};
static Progress progress;
#define CHECK(expr) do { auto status = (expr); if (status != 0) \
    progress.fail(#expr, int(status), __LINE__); } while (0)

struct Problem {
    int m, n, k, ring, warm, rounds, lda, ldb, ldc;
    bool rcr, external;
};
struct Candidate {
    hipModule_t module;
    hipFunction_t fn;
    int grid, threads;
    bool guarded;
};

#ifdef USE_GGML
#include "fixed_ggml.h"
#endif

// Compute an independent scalar FP32 reference once, outside the timed graphs.
// Inputs are exact multiples of 1/8. K <= 2^18 bounds every partial sum by 2^24/64.
template<class T>
__global__ void reference(const T *a, const T *b, float *c, Problem p) {
    int i = blockIdx.y * blockDim.y + threadIdx.y;
    int j = blockIdx.x * blockDim.x + threadIdx.x;
    if (i >= p.m || j >= p.n) return;
    float acc = 0;
    for (int k = 0; k < p.k; ++k)
        acc += float(a[size_t(i)*p.lda+k]) * float(b[p.rcr ? size_t(j)*p.ldb+k : size_t(k)*p.ldb+j]);
    c[size_t(i)*p.n+j] = acc;
}

// Four waves per block, one 16x16 output per wave. Only partial tiles need LDS.
template<class T, class O, bool Rcr, bool Edges>
__global__ void gemm(const T *a, const T *b, O *c, Problem p) {
    int m=p.m, n=p.n, k=p.k;
    using namespace rocwmma;
    int wave = threadIdx.x / 32;
    int lane = threadIdx.x % 32;
    int i = blockIdx.y * 32 + (wave / 2) * 16;
    int j = blockIdx.x * 32 + (wave % 2) * 16;
    if (i >= m || j >= n) return;
    using BLayout = std::conditional_t<Rcr, col_major, row_major>;
    fragment<matrix_a,16,16,16,T,row_major> A;
    fragment<matrix_b,16,16,16,T,BLayout> B;
    fragment<accumulator,16,16,16,float> C;
    fill_fragment(C, 0.f);
    __shared__ float scratch[Edges ? 4 : 1][Edges ? 256 : 1];
    auto *x = reinterpret_cast<T *>(scratch[Edges ? wave : 0]);
    auto *y = Edges ? x + 256 : x;
    for (int t = 0; t < k; t += 16) {
        const T *pa = a + size_t(i)*p.lda + t;
        const T *pb = b + (Rcr ? size_t(j)*p.ldb+t : size_t(t)*p.ldb+j);
        int lda = p.lda, ldb = p.ldb;
        if constexpr (Edges) {
            if (i+16 > m || t+16 > k) {
                for (int z = lane; z < 256; z += 32) {
                    int row = z/16, col = z%16;
                    x[z] = i+row<m && t+col<k ? pa[size_t(row)*lda+col] : T(0.f);
                }
                pa = x; lda = 16;
            }
            if (j+16 > n || t+16 > k) {
                for (int z = lane; z < 256; z += 32) {
                    int row = z/16, col = z%16;
                    y[z] = j+(Rcr ? row : col)<n && t+(Rcr ? col : row)<k
                        ? pb[size_t(row)*ldb+col] : T(0.f);
                }
                pb = y; ldb = 16;
            }
            __builtin_amdgcn_wave_barrier();
        }
        load_matrix_sync(A,pa,lda);
        load_matrix_sync(B,pb,ldb);
        mma_sync(C,A,B,C);
        if constexpr (Edges) __builtin_amdgcn_wave_barrier();
    }
    if constexpr (Edges) {
        if (i+16>m || j+16>n) {
            store_matrix_sync(scratch[wave],C,16,mem_row_major);
            __builtin_amdgcn_wave_barrier();
            for (int z=lane; z<256; z+=32)
                if (i+z/16<m && j+z%16<n)
                    c[size_t(i+z/16)*p.ldc+j+z%16] = O(scratch[wave][z]);
            return;
        }
    }
    auto *dest = c+size_t(i)*p.ldc+j;
    if constexpr (std::is_same_v<O,float>) {
        store_matrix_sync(dest,C,p.ldc,mem_row_major);
    } else {
        fragment<accumulator,16,16,16,O> D;
        static_assert(D.num_elements == C.num_elements);
        for (int z=0; z<C.num_elements; ++z) D[z]=O(C[z]);
        store_matrix_sync(dest,D,p.ldc,mem_row_major);
    }
}

template<class T, class O, bool Rcr>
void launch_rocwmma(T *a,T *b,O *c,Problem p,hipStream_t s) {
    dim3 grid((p.n+31)/32,(p.m+31)/32);
    if ((p.m | p.n | p.k) & 15)
        gemm<T,O,Rcr,true><<<grid,128,0,s>>>(a,b,c,p);
    else
        gemm<T,O,Rcr,false><<<grid,128,0,s>>>(a,b,c,p);
    CHECK(hipGetLastError());
}

template<class T, class O> int measure(Problem p, const std::vector<Candidate> &arms, const char *device) {
    std::ofstream verification(std::string(device)+".verification");
    int m=p.m, n=p.n, k=p.k;
    size_t as=size_t(m)*p.lda, bs=size_t(p.rcr?n:k)*p.ldb, cs=size_t(m)*p.ldc;
    constexpr bool fp16 = std::is_same_v<T,rocwmma::float16_t>;
    constexpr bool fp32 = std::is_same_v<T,float>;
    constexpr bool output_f32 = std::is_same_v<O,float>;
    constexpr auto dtype = fp32 ? HIP_R_32F : fp16 ? HIP_R_16F : HIP_R_16BF;
    constexpr auto output = output_f32 ? HIP_R_32F : dtype;
    hipStream_t s;
#ifdef USE_GGML
    LlamaArm llama(p, fp16, output_f32);
    s=llama.stream;
#else
    CHECK(hipStreamCreate(&s));
#endif
    hipblasHandle_t h;
    CHECK(hipblasCreate(&h)); CHECK(hipblasSetStream(h,s));
    T *a, *b;
    O *c;
    float *gold;
#ifdef USE_GGML
    a=static_cast<T *>(llama.a->data);
    b=static_cast<T *>(llama.b->data);
    c=static_cast<O *>(llama.c->data);
#else
    CHECK(hipMalloc(&a,p.ring*as*sizeof(T)));
    CHECK(hipMalloc(&b,p.ring*bs*sizeof(T)));
    CHECK(hipMalloc(&c,p.ring*cs*sizeof(O)));
#endif
    // Each graph slot has an independent sticky B128 rejection marker.
    // Only explicitly versioned code objects consume the tenth argument.
    bool guarded=std::any_of(arms.begin(),arms.end(),[](const Candidate &a){return a.guarded;});
    uint4 *flags=nullptr;
    std::vector<uint4> markers(p.ring);
    if (guarded) {
        CHECK(hipMalloc(&flags,p.ring*sizeof(uint4)));
        CHECK(hipMemsetAsync(flags,0,p.ring*sizeof(uint4),s));
    }
    // The same untimed copy precedes measurement for every arm in this panel.
    auto check_guard=[&] {
        if (!guarded) return;
        CHECK(hipMemcpy(markers.data(),flags,p.ring*sizeof(uint4),hipMemcpyDeviceToHost));
        int first=-1;
        for (int i=0;i<p.ring;++i) {
            auto q=markers[i];
            if (q.x|q.y|q.z|q.w) {
                // A partial marker in any slot makes attribution unsafe.
                if ((q.x&q.y&q.z&q.w) != 0xffffffffu) {
                    progress.slot=i;
                    progress.fail("corrupt rejection marker",6,__LINE__);
                }
                if (first<0) first=i;
            }
        }
        if (first>=0) {
            progress.slot=first;
            progress.fail("b128_guard_v1 rejected address",6,__LINE__);
        }
    };
    // Keep all argument values and the pointer array alive until *both*
    // executable and captured graphs have been destroyed. Never resize slots.
    struct Slot {
        T *u, *v;
        O *w;
        int rows, cols, depth, lda, ldb, ldc;
        uint4 *flag;
        // HIP consumes the exact parameter count from the kernel's metadata.
        void *args[10]{&u,&v,&w,&rows,&cols,&depth,&lda,&ldb,&ldc,&flag};
        Slot() = default;
        Slot(const Slot &) = delete;
        Slot &operator=(const Slot &) = delete;
    };
    std::vector<Slot> slots(p.ring);
    for (int i=0;i<p.ring;++i) {
        auto &q=slots[i];
        q.flag=flags ? flags+i : nullptr;
        q.u=a+i*as; q.v=b+i*bs; q.w=c+i*cs;
        q.rows=m; q.cols=n; q.depth=k;
        q.lda=p.lda; q.ldb=p.ldb; q.ldc=p.ldc;
    }
    progress={"initialize",-1,-1,-1,-1,{a,b,c},{as*sizeof(T),bs*sizeof(T),cs*sizeof(O)},p.ring};
    CHECK(hipMalloc(&gold,cs*sizeof(float)));
    std::mt19937 rng(37);
    auto initialize=[&](T *ptr,size_t count) {
        std::vector<T> src(count);
        for (auto &v:src) v=T((int(rng()%17)-8)/8.f);
        CHECK(hipMemcpy(ptr,src.data(),count*sizeof(T),hipMemcpyHostToDevice));
    };
    initialize(a,as); initialize(b,bs);
    auto reset=[&] {
        progress.stage="reset";
        for (int i=1;i<p.ring;++i) {
            progress.slot=i;
            CHECK(hipMemcpyAsync(slots[i].u,a,as*sizeof(T),hipMemcpyDeviceToDevice,s));
            CHECK(hipMemcpyAsync(slots[i].v,b,bs*sizeof(T),hipMemcpyDeviceToDevice,s));
        }
        progress.slot=-1;
        CHECK(hipStreamSynchronize(s));
    };
    reset();
    progress.stage="reference";
    reference<T><<<dim3((n+31)/32,(m+3)/4),dim3(32,4),0,s>>>(a,b,gold,p);
    CHECK(hipGetLastError()); CHECK(hipStreamSynchronize(s));
    std::vector<float> ref(cs);
    std::vector<O> out(cs);
    CHECK(hipMemcpy(ref.data(),gold,cs*sizeof(float),hipMemcpyDeviceToHost));
    const int count=arms.size();
    int total=count+(p.external ? (fp32?1:2) : 0);
#ifdef USE_GGML
    ++total;
#endif
    std::vector<hipGraph_t> captured(total);
    std::vector<hipGraphExec_t> graphs(total);
    float one=1.f,zero=0.f;
    for (int t=0;t<total;++t) {
        progress.arm=t;
        auto run=[&](int i) {
            progress.slot=i;
            Slot &q=slots[i];
            T *u=q.u,*v=q.v;
            O *w=q.w;
            if (t<count) {
                CHECK(hipModuleLaunchKernel(arms[t].fn,arms[t].grid,1,1,arms[t].threads,1,1,0,s,q.args,nullptr));
            } else if (t==count) {
                CHECK(hipblasGemmEx(h,p.rcr ? HIPBLAS_OP_T : HIPBLAS_OP_N,HIPBLAS_OP_N,
                    n,m,k,&one,v,dtype,p.ldb,u,dtype,p.lda,&zero,w,output,p.ldc,
                    HIPBLAS_COMPUTE_32F,HIPBLAS_GEMM_DEFAULT));
            } else if (t==count+1) {
                if constexpr (!fp32) {
                    if (p.rcr) launch_rocwmma<T,O,true>(u,v,w,p,s);
                    else launch_rocwmma<T,O,false>(u,v,w,p,s);
                }
            }
#ifdef USE_GGML
            else llama.run(u,v,w);
#endif
        };
        progress.stage="direct";
        run(0);
        CHECK(hipStreamSynchronize(s));
        check_guard();
        progress.stage="capture";
        progress.slot=-1;
        CHECK(hipStreamBeginCapture(s,hipStreamCaptureModeGlobal));
        for (int i=0;i<p.ring;++i) run(i);
        progress.slot=-1;
        CHECK(hipStreamEndCapture(s,&captured[t]));
        CHECK(hipGraphInstantiate(&graphs[t],captured[t],nullptr,nullptr,0));
        progress.stage="poison";
        CHECK(hipMemsetAsync(c,255,p.ring*cs*sizeof(O),s));
        CHECK(hipStreamSynchronize(s));
        progress.stage="verify_graph";
        CHECK(hipGraphLaunch(graphs[t],s)); CHECK(hipStreamSynchronize(s));
        check_guard();
        float max_abs=0, max_scaled=0;
        for (int i:{0,p.ring-1}) {
            progress.stage="verify_copy";
            progress.slot=i;
            CHECK(hipMemcpy(out.data(),slots[i].w,cs*sizeof(O),hipMemcpyDeviceToHost));
            for (size_t z=0;z<cs;++z) {
                int col=z%p.ldc;
                float got=float(out[z]);
                if (col >= n) {
                    if (!std::isnan(got)) {
                        fprintf(stderr,"C padding modified by arm %d at %zu\n",t,z);
                        return 2;
                    }
                    continue;
                }
                float expected=ref[z/p.ldc*n+col];
                float scale=std::max(1.f,std::fabs(expected));
                float tol=2e-5f*scale;
                bool valid=std::isfinite(got) && std::isfinite(expected);
                if constexpr (output_f32) {
                    valid &= std::fabs(got-expected)<=tol && std::round(got*64.f)==expected*64.f;
                } else {
                    // Quantize both endpoints rather than adding a full low-precision ULP.
                    valid &= got >= float(O(expected-tol)) && got <= float(O(expected+tol));
                }
                max_abs=std::max(max_abs,std::fabs(got-expected));
                max_scaled=std::max(max_scaled,std::fabs(got-expected)/scale);
                if (!valid) {
                    fprintf(stderr,"mismatch arm %d slot %d element %zu actual=%a expected=%a\n",t,i,z,got,expected);
                    return 2;
                }
            }
        }
        verification << t << " " << max_abs << " " << max_scaled << std::endl;
        progress.slot=-1;
    }
    hipEvent_t begin,end;
    CHECK(hipEventCreate(&begin)); CHECK(hipEventCreate(&end));
    puts("round,arm,us");
    for (int r=0;r<p.rounds;++r) for (int j=0;j<total;++j) {
        int t=(j+r)%total;
        progress.arm=t;
        progress.round=r;
        usleep(5000);
        reset();
        progress.stage="warmup";
        for (int w=0;w<p.warm;w+=p.ring) {
            progress.warm_graph=w/p.ring;
            CHECK(hipGraphLaunch(graphs[t],s));
            CHECK(hipStreamSynchronize(s));
            check_guard();
        }
        progress.warm_graph=-1;
        progress.stage="timed";
        CHECK(hipEventRecord(begin,s));
        CHECK(hipGraphLaunch(graphs[t],s));
        CHECK(hipEventRecord(end,s)); CHECK(hipEventSynchronize(end));
        check_guard();
        float ms;
        CHECK(hipEventElapsedTime(&ms,begin,end));
        printf("%d,%d,%.9f\n",r,t,ms*1000.0/p.ring);
    }
    progress.stage="teardown";
    progress.arm=progress.round=-1;
    for (auto graph:graphs) CHECK(hipGraphExecDestroy(graph));
    for (auto graph:captured) CHECK(hipGraphDestroy(graph));
    CHECK(hipEventDestroy(begin)); CHECK(hipEventDestroy(end));
    CHECK(hipblasDestroy(h));
    CHECK(hipFree(gold));
    if (flags) CHECK(hipFree(flags));
#ifndef USE_GGML
    CHECK(hipFree(a)); CHECK(hipFree(b)); CHECK(hipFree(c));
    CHECK(hipStreamDestroy(s));
#endif
    return 0;
}

int main(int argc,char **argv) {
    if (argc<15 || (argc-15)%4) return 1;
    hipDeviceProp_t props{};
    CHECK(hipGetDeviceProperties(&props,0));
    if (std::string(props.gcnArchName).substr(0,7)!="gfx1100") return 3;
    char bus[64];
    CHECK(hipDeviceGetPCIBusId(bus,sizeof(bus),0));
    for (char *ptr=bus; *ptr; ++ptr) *ptr=std::tolower(*ptr);
    auto automatic=[&] {
        std::string policy;
        std::ifstream(std::string("/sys/bus/pci/devices/")+bus+"/power_dpm_force_performance_level") >> policy;
        if (policy!="auto") {
            fprintf(stderr,"expected AUTO on %s, observed '%s'\n",bus,policy.c_str());
            std::exit(5);
        }
    };
    automatic();
    std::ofstream(argv[10]) << props.name << " HIP " << HIP_VERSION_MAJOR << "." << HIP_VERSION_MINOR << " " << bus;
    Problem p{atoi(argv[1]),atoi(argv[2]),atoi(argv[3]),atoi(argv[4]),atoi(argv[5]),atoi(argv[6]),
              atoi(argv[11]),atoi(argv[12]),atoi(argv[13]),
              std::string(argv[7])=="rcr",atoi(argv[8])!=0};
    std::vector<Candidate> arms;
    for (int i=15;i<argc;i+=4) {
        Candidate item{};
        CHECK(hipModuleLoad(&item.module,argv[i]));
        CHECK(hipModuleGetFunction(&item.fn,item.module,argv[i+1]));
        const std::string symbol=argv[i+1], suffix="__b128_guard_v1";
        item.guarded=symbol.size()>=suffix.size() &&
            symbol.compare(symbol.size()-suffix.size(),suffix.size(),suffix)==0;
        item.grid=atoi(argv[i+2]); item.threads=atoi(argv[i+3]);
        arms.push_back(item);
    }
    using F=rocwmma::float16_t;
    using B=rocwmma::bfloat16_t;
    const bool wide=std::string(argv[14])=="fp32";
    int result;
    if (std::string(argv[9])=="fp16") result=wide ? measure<F,float>(p,arms,argv[10]) : measure<F,F>(p,arms,argv[10]);
    else if (std::string(argv[9])=="bf16") result=wide ? measure<B,float>(p,arms,argv[10]) : measure<B,B>(p,arms,argv[10]);
    else result=measure<float,float>(p,arms,argv[10]);
    for (auto item:arms) CHECK(hipModuleUnload(item.module));
    automatic();
    return result;
}
