"""Optional PyTorch GEMM reference for S6. No timing or search dependencies."""

from S0_algorithm.gemm import ACCUMULATOR, leading_dimensions


def strides(m, n, k, layout, lda, ldb, ldc):
    """Return element strides, preserving each logical matrix's orientation."""
    if any(type(x) is not int or x <= 0 for x in (m, n, k, lda, ldb, ldc)):
        raise ValueError("MNK and leading dimensions must be positive integers")
    limits = leading_dimensions(m, n, k, layout, (0, 0, 0))
    ld = (lda, ldb, ldc)
    if any(x < limit for x, limit in zip(ld, limits)):
        raise ValueError(f"leading dimensions {ld} smaller than layout requires {limits}")
    return tuple((x, 1) if order == "r" else (1, x) for order, x in zip(layout, ld))


def prepare(m, n, k, layout, dtype, lda, ldb, ldc, device="cuda"):
    """Allocate one independent input/output slot outside the measured loop."""
    import torch

    if dtype not in ("fp16", "bf16", "fp32"):
        raise ValueError(f"No native torch.mm reference for {dtype}")
    types = {"fp16": torch.float16, "bf16": torch.bfloat16, "fp32": torch.float32}
    shape = ((m, k), (k, n), (m, n))
    step = strides(m, n, k, layout, lda, ldb, ldc)
    a, b, c = (torch.empty_strided(size, stride, device=device, dtype=types[t])
               for size, stride, t in zip(shape, step, (dtype, dtype, ACCUMULATOR[dtype])))
    # Exact dyadic inputs keep validation independent of reduction order for
    # ordinary K. Seed torch once in the caller to reproduce the whole ring.
    for matrix in (a, b):
        matrix.random_(-8, 9).mul_(0.125)
    c.fill_(float("nan"))
    if (a.stride(), b.stride(), c.stride()) != step:
        raise RuntimeError("PyTorch allocation did not preserve the requested strides")
    return a, b, c


def mm(a, b, c):
    """Write directly to preallocated C. Never cast a low-precision result."""
    import torch

    if a.dtype == b.dtype == c.dtype == torch.float32:
        return torch.mm(a, b, out=c)
    if a.dtype != b.dtype or a.dtype not in (torch.float16, torch.bfloat16) or c.dtype != torch.float32:
        raise ValueError("Expected matching FP16/BF16 inputs and FP32 output")
    return torch.mm(a, b, out=c, out_dtype=torch.float32)


def verify(a, b, c):
    """Check every logical output against an independent CPU FP64 computation."""
    import torch

    expected = a.cpu().double() @ b.cpu().double()
    torch.testing.assert_close(c.cpu(), expected.float(), rtol=1e-5, atol=1e-5)
