#include <hip/hip_runtime.h>
#define EPS 1e-6f
__device__ float freq(int i){return powf(1.e6f,-i/32.f);}
#include "ops.h"
