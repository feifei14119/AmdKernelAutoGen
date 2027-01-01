"""Construct a rocprofv3 ATT invocation without choosing a decoder build."""
import re


def capture_command(profiler, program, *, symbol, directory, decoder, simd, cu, first, last, mask=None):
    if not program or not symbol or not 1 <= first <= last:
        raise ValueError("invalid ATT target or iteration range")
    args = [profiler, "--att", "--att-simd-select", simd, "--att-target-cu", cu,
            "--att-library-path", decoder, "--kernel-include-regex", "^" + re.escape(symbol) + "$",
            "--kernel-iteration-range", f"[{first}-{last}]"]
    if mask is not None:
        args.extend(["--att-shader-engine-mask", mask])
    return list(map(str, [*args, "-d", directory, "--", *program]))
