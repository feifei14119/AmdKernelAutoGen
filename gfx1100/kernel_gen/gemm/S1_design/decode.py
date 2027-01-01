"""CPU-only Wave32 GEMV plans. Dense, aligned RCR/RRR input, row-major C.

For 16-bit inputs one TG never crosses a row. FP32 outer products instead
use four-row groups or one contiguous vector for singleton dimensions. Each L-lane
subgroup sums K in eight-element packs and a DPP butterfly fits within a SIMD
row. A 16-byte C vector is owned by either one subgroup or one full wave.
No model, shape list or timing history is used for candidate generation.
"""

from dataclasses import asdict, dataclass
from itertools import product
import json
from math import ceil
from pathlib import Path


@dataclass(frozen=True)
class Problem:
    m: int
    n: int
    k: int
    dtype: str
    output: str
    lda: int
    ldb: int
    ldc: int
    layout: str = "rcr"

    @property
    def width(self):
        return 4 if self.output == "fp32" else 8

    @property
    def outer(self):
        return self.dtype == "fp32" and self.layout == "rrr" and self.k == 1

    def __post_init__(self):
        if ((not self.outer and self.dtype not in ("fp16", "bf16"))
                or self.output not in (self.dtype, "fp32")):
            raise ValueError("expected FP16/BF16 with matching or FP32 output, or FP32 RRR outer")
        if self.layout not in ("rrr", "rcr"):
            raise ValueError("decode expects RCR or RRR")
        dims = (self.m, self.n, self.k, self.lda, self.ldb, self.ldc)
        if not all(type(x) is int and 0 < x < 2**31 for x in dims):
            raise ValueError("positive int32 dimensions and strides required")
        if self.lda < self.k or self.ldb < (self.n if self.layout == "rrr" else self.k) or self.ldc < self.n:
            raise ValueError("overlapping rows")
        if self.outer:
            if (self.lda != 1 or (self.m != 1 and self.m % 4)
                    or (self.n == 1 and (self.ldc != 1 or self.m == 1))
                    or (self.n > 1 and (self.n | self.ldc) % 4)
                    or self.m*self.ldc*4 > 2**32):
                raise ValueError("outer requires contiguous A and complete aligned vectors")
            return
        if self.layout == "rrr" and self.n % 8:
            raise ValueError("RRR B rows require complete B128 vectors")
        if (self.k | self.lda | self.ldb) % 8 or (self.n | self.ldc) % self.width:
            raise ValueError("B128 requires K, lda, ldb multiples of 8 and N, ldc whole output vectors")
        if max(self.m*self.lda*2, (self.n if self.layout == "rcr" else self.k)*self.ldb*2, self.m*self.ldc*(16//self.width)) > 2**32:
            raise ValueError("32-bit byte offsets exceeded")


@dataclass(frozen=True)
class Plan:
    problem: Problem
    lanes: int
    parts: int
    waves: int
    unroll: int

    @property
    def columns(self):
        if self.problem.layout == "rrr" and not self.problem.outer:
            return 8
        return self.problem.width // self.parts

    @property
    def tile_n(self):
        return self.threads // self.lanes * self.columns

    @property
    def tile_k(self):
        return 1 if self.problem.outer else self.lanes * 8

    @property
    def threads(self):
        return 32 * self.waves

    @property
    def row_tiles(self):
        return ceil((self.problem.m if self.problem.n == 1 else self.problem.n) / self.tile_n)

    @property
    def grid(self):
        if self.problem.outer:
            return self.row_tiles * (1 if self.problem.n == 1 else ceil(self.problem.m/4))
        return self.problem.m * self.row_tiles

    @property
    def steps(self):
        return self.problem.k // self.tile_k

    @property
    def requests(self):
        if self.problem.outer:
            return int(self.problem.m > 1) + int(self.problem.n > 1)
        return self.unroll * (1 + self.columns)

    @property
    def symbol(self):
        return f"decode_l{self.lanes}_p{self.parts}_w{self.waves}_u{self.unroll}"

    def validate(self):
        if self.problem.layout == "rrr" and (self.parts != 1 or self.unroll != 1 or
                                             (self.problem.outer and self.lanes != 1)):
            raise ValueError("RRR requires whole vectors and one pack per step")
        if self.lanes not in (1, 2, 4, 8, 16) or self.waves not in (1, 2, 4, 8):
            raise ValueError("invalid Wave32 subdivision")
        if (self.parts <= 0 or self.problem.width % self.parts
                or (self.parts != 1 and self.parts*self.lanes != 32)):
            raise ValueError("split output vectors must own one whole wave")
        if self.problem.k % self.tile_k or self.unroll <= 0 or self.steps % self.unroll:
            raise ValueError("incomplete reduction")
        if self.requests > 32 or self.unroll*self.tile_k*2 > 4096:
            raise ValueError("VM window or signed instruction displacement exceeded")
        if self.grid > 2**31-1:
            raise ValueError("oversized grid")

    def as_dict(self):
        return dict(**asdict(self), symbol=self.symbol, grid=self.grid, threads=self.threads,
                    vector_axis="M" if self.problem.n == 1 else "N",
                    tile_m=(self.tile_n if self.problem.n == 1 else
                            min(self.problem.m, 4) if self.problem.outer else 1),
                    tile_n=1 if self.problem.n == 1 else self.tile_n, tile_k=self.tile_k, columns=self.columns,
                    steps=self.steps, vm_requests=self.requests, lds=0, accumulator="fp32")


def explore(problem, count=4):
    """Enumerate legal geometry, rank by useful data/issue and diversify ownership."""
    if count < 1:
        raise ValueError("count must be positive")
    if problem.outer:
        return [Plan(problem, 1, 1, w, 1) for w in (1, 2, 4, 8)][:count]
    hw = json.loads((Path(__file__).parent / "hw_profile/rx7900xtx.json").read_text())["base_parameters"]
    parallel = hw["wgp"] * hw["simds_per_wgp"]
    pool = []
    for lanes, parts, waves in product((16, 8, 4, 2, 1), (1, 2, 4, 8), (1, 2, 4, 8)):
        if problem.width % parts or (parts > 1 and lanes*parts != 32):
            continue
        if problem.k % (8*lanes):
            continue
        steps = problem.k // (8*lanes)
        columns = problem.width // parts
        for unroll in range(1, min(steps, 32//(columns+1), 4096//(16*lanes)) + 1):
            if steps % unroll:
                continue
            if problem.layout == "rrr" and (parts != 1 or unroll != 1):
                continue
            plan = Plan(problem, lanes, parts, waves, unroll)
            if waves > 1 and plan.tile_n//waves >= problem.n:
                continue
            columns = plan.columns
            plan.validate()
            # A is reused across 'columns' dot products. Count the issued packs,
            # empty lanes at row ends and under-filled SIMDs. These are ranking
            # proxies, not cycle predictions or correctness exclusions.
            waves_total = plan.grid*waves
            lines = ceil(hw["line_bytes"]/(16*lanes))
            packs = steps*(columns*lines + 1)
            dot = (4 if problem.layout == "rcr" else 8)*steps*columns
            reduction = columns*(lanes.bit_length()-1) + (2*problem.width if parts > 1 else 0)
            loop_control = 6 * (steps//unroll - 1)
            issue = max(waves_total, parallel) * (packs + dot + reduction + loop_control)
            issue *= max(1, hw["wgp"]/plan.grid)
            registers = 32 + 4*plan.requests
            resident = min(hw["waves_per_simd"], hw["vgpr_per_simd"] //
                           (ceil(registers/hw["vgpr_granule_wave32"])*hw["vgpr_granule_wave32"]))
            in_flight = min(waves_total, parallel*resident) * plan.requests
            pool.append((issue, -in_flight, plan))
    ranked = sorted(pool, key=lambda t: t[:2])
    chosen = []
    for key in (lambda p: (p.lanes, p.parts), lambda p: (p.lanes, p.parts, p.waves), lambda p: p):
        seen = {key(p) for p in chosen}
        for _, _, plan in ranked:
            if key(plan) not in seen:
                seen.add(key(plan))
                chosen.append(plan)
    # Split groups increase available waves for narrow rows but need a gather.
    # Reserve two distinct gather-free candidates before sampling split groups.
    preferred = [p for p in chosen if p.parts == 1][:2]
    return (preferred + [p for p in chosen if p not in preferred])[:count]
