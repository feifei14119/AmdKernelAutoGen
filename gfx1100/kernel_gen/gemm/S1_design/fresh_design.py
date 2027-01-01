"""Resolve new Design arguments before freezing a GEMM job."""

from gemm_types import OP


def fresh_options(extra):
    """Resolve the product backend for peak and aligned fixed FP16 RCR jobs."""
    args = list(extra) or ["--mode", "peek-perf"]
    keys = {x.partition("=")[0] for x in args}

    def value(flag, default=None):
        for i in reversed(range(len(args))):
            name, sep, inline = args[i].partition("=")
            if name == flag:
                if sep:
                    return inline
                if i + 1 < len(args) and not args[i + 1].startswith("-"):
                    return args[i + 1]
                return default
        return default

    # Ranking alone must not change the default mode or hide positional
    # dimensions from Product selection. Forward the original argv unchanged.
    start = 0
    while start < len(args) and args[start].partition("=")[0] == "--objective":
        start += 1 if "=" in args[start] else 2
    if "--mode" not in keys and (keys & {"--wave-range", "--pre-shuffle"}
                                 or start == len(args) and value("--objective") == "steady"):
        args.extend(["--mode", "peek-perf"])
    peak = value("--mode") == "peek-perf"
    if not peak:
        # Do not reinterpret layout, tails, or explicitly selected legacy backends.
        start = args.index("--mnk")+1 if "--mnk" in args else start
        dims = args[start:start+3]
        if (value("--layout") != "rcr" or value("--dtype", "fp16") != "fp16"
                or value("--instruction", OP["fp16"]) != OP["fp16"]
                or value("--synthesize") == "0" or len(dims) != 3
                or any(not x.isdecimal() or int(x) % 16 for x in dims)):
            return args
    if keys & {
        "--trials",
        "--top-k",
        "--group-winners",
        "--representatives",
        "--candidates",
        "--diverse",
    }:
        return args
    if "--portfolio" not in keys:
        args.append("--portfolio")
    if (
        value("--dtype", "fp16") != "fp16"
        or value("--instruction", OP["fp16"]) != OP["fp16"]
    ):
        return args
    if "--synthesize" not in keys:
        args.append("--synthesize")
    if (
        not keys & {"--products-only", "--materialize-seeds"}
        and value("--synthesize") != "0"
    ):
        args.append("--materialize-seeds")
    return args
