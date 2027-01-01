"""Problem geometry and gfx1100 wave32 instruction operands shared by design stages."""
from dataclasses import dataclass

from algorithm_input import gemm

BYTES = {dtype: gemm.ELEMENT_BYTES[dtype] for dtype in gemm.ACCUMULATOR}
# Per lane, for one A or B operand of a wave32 WMMA or scalar FMA.
FRAGMENT_VGPRS = {"fp16": 8, "bf16": 8, "int8": 4, "fp32": 1}
OP = {"fp16": "v_wmma_f32_16x16x16_f16", "bf16": "v_wmma_f32_16x16x16_bf16",
      "int8": "v_wmma_i32_16x16x16_iu8 (signed A/B)", "fp32": "v_fma_f32"}


def instruction_family(dtype):
    return "fma" if dtype == "fp32" else "wmma"


def instruction_mnk(dtype):
    """Wave32 output fragment and reduction step of one WMMA or VALU instruction."""
    return (4, 8, 1) if instruction_family(dtype) == "fma" else (16, 16, 16)


def divup(x, y):
    return (x+y-1)//y


@dataclass(frozen=True)
class Problem:
    m: int
    n: int
    k: int
    dtype: str
    layout: str
    padding: tuple

    @property
    def ld(self):
        return gemm.leading_dimensions(self.m, self.n, self.k, self.layout, self.padding)

    @property
    def allocation_bytes(self):
        widths = (BYTES[self.dtype], BYTES[self.dtype], 4)
        return sum((cols if axis == "c" else rows) * ld * width for rows, cols, axis, ld, width in
                   zip((self.m,self.k,self.m), (self.k,self.n,self.n), self.layout, self.ld, widths))


@dataclass(frozen=True)
class Tile:
    waves_m: int
    waves_n: int
    repeat_m: int
    repeat_n: int
    bk: int  # K elements per workgroup panel (TileK).
    lds: bool
    lds_pad: int
    m_fast: bool
    prefetch: int = 0  # future K tiles held in VGPRs, in addition to ping-pong LDS
    stagger: int = 0   # starting K-tile offset per workgroup, cyclic
    lds_buffers: int | None = None
    panels_per_batch: int = 1
    vgpr_buffers: int | None = None

    pipeline: str = "auto"

    def wave_mn(self, dtype):
        m, n, _ = instruction_mnk(dtype)
        return m * self.repeat_m, n * self.repeat_n
