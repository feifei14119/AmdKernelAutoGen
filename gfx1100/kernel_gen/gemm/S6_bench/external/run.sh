#!/bin/bash
set -eu
cd "$(dirname "$0")/../.."
read batch symbol m n k ring warm < <(python3 -B -c 'from S6_bench.pytorch.measure_pair import current, rotation
s=current()[0]
p=s["problem"]
m,n,k=(p[x] for x in "mnk")
if (p!=dict(m=m,n=n,k=k,dtype="fp16",layout="rcr",padding=[0]*3,ld=[k,k,n])
    or m%32 or n%32 or k%16 or s["packed"] or s["output"]!="fp32"
    or s["launch"]["grid"]!=48 or s["launch"]["threads"]!=128):
    raise ValueError("需要无预排布的完整 FP16 RCR 分块、48 TG、128 线程")
print(s["batch"],s["symbol"],m,n,k,*rotation(s))')
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
python3 -B -m S6_bench.external.comparison start > "$tmp/start.json"
test -f S6_bench/rocWMMA/library/include/rocwmma/rocwmma.hpp
llvm=/opt/rocm/llvm/bin
"$llvm/clang" -target amdgcn-amd-amdhsa -mcpu=gfx1100 -c S5_isaOpt/out/hardware/recommended.s -o "$tmp/a.o"
"$llvm/ld.lld" -shared "$tmp/a.o" -o "$tmp/a.co"
cd S6_bench
mkdir -p out/$batch
hipcc -O3 -DBENCH_M="$m" -DBENCH_N="$n" -DBENCH_K="$k" -DBENCH_RING="$ring" -DBENCH_WARM="$warm" --offload-arch=gfx1100 -IrocWMMA/library/include external/bench.cpp -lhipblas -o "$tmp/bench"
"$tmp/bench" "$tmp/a.co" "$symbol" "$tmp/device" > "$tmp/results"
(cd .. && python3 -B -m S6_bench.external.comparison "$tmp")
mv "$tmp/results" out/$batch/external.csv
