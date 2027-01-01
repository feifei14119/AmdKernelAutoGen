#include "llama.h"
#include <algorithm>
#include <cmath>

static llama_context *ctx;
static int vocab;
extern "C" int init(const char *file){
    llama_backend_init();
    if(!llama_supports_gpu_offload()) return 1;
    auto mp=llama_model_default_params();
    mp.n_gpu_layers=999;
    auto model=llama_model_load_from_file(file,mp);
    if(!model) return 2;
    vocab=llama_vocab_n_tokens(llama_model_get_vocab(model));
    auto cp=llama_context_default_params();
    cp.n_ctx=512;
    cp.n_batch=128;
    cp.n_ubatch=128;
    cp.n_threads=4;
    cp.n_threads_batch=4;
    ctx=llama_init_from_model(model,cp);
    return ctx ? 0 : 3;
}

extern "C" int step(llama_token *ids,int n){
    if(n>1) llama_memory_clear(llama_get_memory(ctx),false);
    if(llama_decode(ctx,llama_batch_get_one(ids,n))) return -1;
    auto scores=llama_get_logits_ith(ctx,-1);
    if(!scores) return -1;
    auto best=std::max_element(scores,scores+vocab);
    return std::isfinite(*best) ? best-scores : -1;
}
