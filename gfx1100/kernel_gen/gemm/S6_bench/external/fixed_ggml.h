// llama.cpp's actual graph execution. The internal context is only used to
// retrieve the HIP stream for identical graph capture and event boundaries.
#include "ggml-backend-impl.h"
#include "ggml-cuda/common-context.cuh"

struct LlamaArm {
    ggml_backend_t backend;
    ggml_context *ctx;
    ggml_tensor *a, *b, *c;
    ggml_cgraph *graph;
    hipStream_t stream;
    std::vector<ggml_backend_buffer_t> buffers;

    void allocate(ggml_tensor *t, size_t stride, int slots) {
        auto buffer=ggml_backend_alloc_buffer(backend,
            std::max(stride,ggml_nbytes(t))*slots+4096);
        if (!buffer) std::abort();
        buffers.push_back(buffer);
        CHECK(ggml_backend_tensor_alloc(buffer,t,ggml_backend_buffer_get_base(buffer)));
    }

    LlamaArm(Problem p, bool fp16, bool wide) {
        backend=ggml_backend_cuda_init(0);
        if (!backend || !p.rcr || p.ldc!=p.n) std::abort();
        ggml_backend_synchronize(backend);
        stream=static_cast<ggml_backend_cuda_context *>(backend->context)->streams[0][0];
        if (!stream) std::abort();
        ctx=ggml_init({1<<20,nullptr,true});
        auto dtype=fp16 ? GGML_TYPE_F16 : GGML_TYPE_BF16;
        auto matrix=[&](int rows, int ld) {
            auto t=ggml_new_tensor_2d(ctx,dtype,p.k,rows);
            t->nb[1]=size_t(ld)*ggml_element_size(t);
            t->nb[2]=t->nb[3]=t->nb[1]*rows;
            allocate(t,t->nb[2],p.ring);
            return t;
        };
        a=matrix(p.m,p.lda);
        b=matrix(p.n,p.ldb);
        auto product=ggml_mul_mat(ctx,b,a);
        if (product->type!=GGML_TYPE_F32 || !ggml_prec_set_acc(product,GGML_PREC_F32)
            || !ggml_backend_supports_op(backend,product)) {
            fputs("llama.cpp HIP backend does not support this multiplication\n",stderr);
            std::exit(4);
        }
        allocate(product,ggml_nbytes(product),wide ? p.ring : 1);
        c=product;
        if (!wide) {
            c=ggml_cast(ctx,product,dtype);
            if (!ggml_backend_supports_op(backend,c)) std::exit(4);
            allocate(c,ggml_nbytes(c),p.ring);
        }
        graph=ggml_new_graph_custom(ctx,16,false);
        ggml_build_forward_expand(graph,c);
    }
    void run(void *u,void *v,void *w) {
        a->data=u; b->data=v; c->data=w;
        CHECK(ggml_backend_graph_compute_async(backend,graph));
    }
    ~LlamaArm() {
        for (auto buffer:buffers) ggml_backend_buffer_free(buffer);
        ggml_free(ctx);
        ggml_backend_free(backend);
    }
};
