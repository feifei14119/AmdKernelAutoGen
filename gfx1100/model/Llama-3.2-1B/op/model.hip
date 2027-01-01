#include <hip/hip_runtime.h>
#define EPS 1e-5f
__device__ float freq(int i){
    float f=powf(500000.f,-i/32.f);
    float t=fminf(1.f,fmaxf(0.f,(8192.f*f/6.283185307f-1.f)/3.f));
    return f*(t+(1.f-t)/32.f);
}
#include "ops.h"
