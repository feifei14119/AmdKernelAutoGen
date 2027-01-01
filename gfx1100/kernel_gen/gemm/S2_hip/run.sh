#!/usr/bin/env bash
# Compile one frozen HIP candidate and check every C element on gfx1100.
set -euo pipefail
dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
rocm=${ROCM_PATH:-/opt/rocm}
export LD_LIBRARY_PATH="$rocm/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

usage() {
    echo "Usage: S2_hip/run.sh PLAN.json [--kernel SYMBOL] [--mnk M N K] [--padding PA PB PC] [--source KERNEL.hip | --code-object FILE.co] [--json RESULT.json]"
    echo "Defaults: design_order[0] and S2_hip/<kernel_symbol>.hip"
}
if [[ ${1:-} == --help || ${1:-} == -h ]]; then usage; exit 0; fi
if (( $# == 0 )); then usage >&2; exit 2; fi
plan=$(realpath -e -- "$1")
shift
candidate= source_file= object= output=
overrides=()
while (( $# )); do
    if (( $# < 2 )) || [[ -z $2 ]]; then usage >&2; exit 2; fi
    case "$1" in
        --kernel)
            if [[ -n $candidate ]]; then echo "Select only one candidate" >&2; exit 2; fi
            candidate=$2 ;;
        --mnk|--padding)
            if (( $# < 4 )); then usage >&2; exit 2; fi
            overrides+=("$1" "$2" "$3" "$4")
            shift 2 ;;
        --source) source_file=$2 ;;
        --code-object) object=$2 ;;
        --json) output=$2 ;;
        *) usage >&2; exit 2 ;;
    esac
    shift 2
done
if [[ -n $object && -n $source_file ]]; then usage >&2; exit 2; fi
mkdir -p "$dir/out/.build"
work=$(mktemp -d "$dir/out/.build/verify.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT

# Keep plan selection and validation outside the kernel. Pass only checked fields to verify.cpp.
python3 -B "$dir/../S1_design/contract.py" "$plan" --kernel "$candidate" "${overrides[@]}" > "$work/candidate.json"
entry=$(jq -r .kernel_symbol "$work/candidate.json")
backend=$(realpath -e -- "${object:-${source_file:-$dir/$entry.hip}}")
if [[ -n $output && ( $output -ef $plan || $output -ef $backend ) ]]; then
    echo "Result file must be separate from the plan and implementation" >&2
    exit 2
fi
hipcc="$rocm/bin/hipcc"
flags=(-std=c++17 --offload-arch=gfx1100)
if [[ -z $object ]]; then
    object="$work/kernel.co"
    "$hipcc" "${flags[@]}" -O3 --genco --no-gpu-bundle-output -mno-wavefrontsize64 "$backend" -o "$object"
fi
# All designs share the same host ABI. Only host build inputs belong in this key.
compiler=$("$hipcc" --version)
host_flags=("${flags[@]}" -O2 -lamd_comgr)
host_key=$({
    printf '%s\0' "$(realpath -e -- "$hipcc")" "$compiler" "${host_flags[@]}" \
        "${HIPCC_COMPILE_FLAGS_APPEND:-}" "${HIPCC_LINK_FLAGS_APPEND:-}"
    cat "$dir/verify.cpp" "$dir/../common/preshuffle.inc"
} | sha256sum | cut -d' ' -f1)
verifier="$dir/out/.build/verify-$host_key"
if [[ ! -x $verifier ]]; then
    "$hipcc" "${host_flags[@]}" "$dir/verify.cpp" -o "$work/verify"
    mv -f -- "$work/verify" "$verifier"
fi
fields=$(jq -r '[.kernel_symbol,.problem.dtype,.problem.layout,.problem.m,.problem.n,.problem.k,
                 .problem.ld[],.grid,.threads,.lds] | @tsv' "$work/candidate.json")
IFS=$'\t' read -ra args <<< "$fields"
"$verifier" "$object" "${args[@]}" > "$work/checked.json"
jq -r --arg name "$entry" '"\($name) 通过，逐元素校验 \(.verification.verified_outputs) 个 C 元素和 \(.verification.padding_elements) 个 padding 元素。"' "$work/checked.json"
if [[ -n $output ]]; then
    jq -s --arg plan "$plan" --arg backend "$backend" --arg compiler "$compiler" \
        --arg co_hash "$(sha256sum < "$object" | cut -d' ' -f1)" \
        '.[0] + .[1] + {plan_file:$plan,backend:$backend,
                        compiler:$compiler,code_object_sha256:$co_hash}' \
        "$work/candidate.json" "$work/checked.json" > "$output"
fi
