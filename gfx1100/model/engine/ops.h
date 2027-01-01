#include <hip/hip_bfloat16.h>
using B=hip_bfloat16;
#define OP extern "C" __global__ void
#define IDX int i=blockIdx.x*blockDim.x+threadIdx.x
OP embed(B* x,B* w,int* ids,int h){
    IDX; x[i]=w[ids[i/h]*h+i%h];
}
OP norm(B* y,B* x,B* w,int h){
    __shared__ float s[256];
    int t=threadIdx.x, off=blockIdx.x*h;
    float a=0;
    for(int j=t;j<h;j+=256){float v=x[off+j];a+=v*v;}
    s[t]=a;
    for(int d=128;d;d/=2){__syncthreads();if(t<d)s[t]+=s[t+d];}
    __syncthreads();
    float r=rsqrtf(s[0]/h+EPS);
    for(int j=t;j<h;j+=256)y[off+j]=B(float(x[off+j])*r*float(w[j]));
}
OP add(B* x,B* y){IDX;x[i]=B(float(x[i])+float(y[i]));}
OP gate(B* x,B* y){IDX;float a=x[i];x[i]=B(a/(1.f+expf(-a))*float(y[i]));}
// Rotate split halves, optionally append to a layer's KV cache.
OP prepare(B* dst,B* src,B* bias,int width,int* state,int rotate,int cache){
    int pos=state[1];
    IDX;
    int j=i%64;
    float a=float(src[i])+(bias?float(bias[i%width]):0.f);
    if(rotate){
        int k=i^32;
        float b=float(src[k])+(bias?float(bias[k%width]):0.f);
        float angle=(pos+i/width)*freq(j%32);
        a=a*cosf(angle)+(j<32?-b:b)*sinf(angle);
    }
    // KV layout [kv_head, 512, 64], Q remains [time, head, 64].
    int offset=(i%width/64*512+pos+i/width)*64+j;
    dst[cache ? offset : i]=B(a);
}
// QK and PV use [head, block, query, column]. Normalize across all blocks.
OP probabilities(float* scores,B* probs,int m,int blocks,int* state){
    int row=blockIdx.x%m,t=threadIdx.x;
    int index=(blockIdx.x/m*blocks*m+t/128*m+row)*128+t%128;
    int length=state[1]+row+1;
    __shared__ float r[512];
    float x=t<length ? float(scores[index])*0.125f : -INFINITY;
    r[t]=x;
    for(int d=blockDim.x/2;d;d/=2){
        __syncthreads();
        if(t<d)r[t]=fmaxf(r[t],r[t+d]);
    }
    __syncthreads();
    float e=expf(x-r[0]);
    __syncthreads();
    r[t]=e;
    for(int d=blockDim.x/2;d;d/=2){
        __syncthreads();
        if(t<d)r[t]+=r[t+d];
    }
    __syncthreads();
    if(t<blocks*128)probs[index]=B(e/r[0]);
}

OP merge_heads(B* out,float* parts,int m,int blocks,int heads){
    int row=blockIdx.x/heads, head=blockIdx.x%heads;
    float value=0;
    for(int b=0;b<blocks;b++)
        value+=float(parts[((head*blocks+b)*m+row)*64+threadIdx.x]);
    out[blockIdx.x*64+threadIdx.x]=B(value);
}

// State: completion code, KV position, prompt length, output length, token IDs.
OP select_token(float* logits,int vocab,int* ids,int* state,int* guard,int e0,int e1,int e2){
    __shared__ float scores[256];
    __shared__ int indices[256];
    int t=threadIdx.x;
    int pos=state[1];
    logits+=(pos ? 0 : state[2]-1)*vocab;
    float best=-INFINITY;
    int idx=vocab;
    for(int j=t;j<vocab;j+=256){
        float value=logits[j];
        if(!isfinite(value)) atomicExch(state,2);
        if(value>best){best=value;idx=j;}
    }
    scores[t]=best;
    indices[t]=idx;
    for(int d=128;d;d/=2){
        __syncthreads();
        if(t<d && (scores[t+d]>scores[t] ||
            (scores[t+d]==scores[t] && indices[t+d]<indices[t]))){
            scores[t]=scores[t+d];
            indices[t]=indices[t+d];
        }
    }
    __syncthreads();
    if(!t){
        int token=indices[0];
        if(guard[0]|guard[1]|guard[2]|guard[3]) state[0]=3;
        if(state[0]) return;
        if(token==e0 || token==e1 || token==e2){state[0]=1;return;}
        ids[0]=token;
        state[4+state[3]++]=token;
        state[1]=pos ? pos+1 : state[2];
    }
}
