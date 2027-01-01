"""Shared physical mapping for direct and one-sided LDS FP16 RCR pipelines.

Fragment i of operand X has its own ring. At half-tile t we can overwrite the
registers just consumed by t-1 with the operands of t+depth[X,i]-1. Depth one
therefore has no prefetch. The same mapping drives the HIP and ASM emitters.
"""

from collections import Counter
from dataclasses import dataclass
from math import gcd, lcm
from pathlib import Path

from asm_opt.core import require
from S3_asm.generate import Unsupported

TEMPLATES = Path(__file__).parent / "templates"


@dataclass(frozen=True)
class Fragment:
    side: str
    index: int
    depth: int
    address: int
    start: int

    def reg(self, t):
        return self.start + 8 * (t % self.depth)


def period(b):
    """Number of K32 steps in the shortest joint rotation."""
    p = b.pipe
    depths = [d for side in "AB" for d in p["fragment_depths"][side]]
    return lcm(p["lds_slots"] or 1, p["copy_slots"] or 1, *(d // gcd(d, 2) for d in depths))


class Mapping:
    def __init__(self, b):
        p = b.pipe
        self.name = b.cand["kernel_symbol"]
        self.staged = p["staged"]
        self.m, self.n = p["wave_repeat_mn"]
        self.length = dict(A=self.m, B=self.n)
        self.depths = p["fragment_depths"]
        self.panel = self.length.get(self.staged, 0)
        self.cols = self.m + self.n
        self.copy = self.cols + (5 if self.staged else 0)
        self.lds = 2 * self.panel * 32 * 32 * 2
        self.period = period(b)
        self.fragments = {}
        cursor = (self.copy + self.panel * 4 * p["copy_slots"] + 7) // 8 * 8
        for side in "AB":
            for i, d in enumerate(self.depths[side]):
                self.fragments[side, i] = Fragment(side, i, d, len(self.fragments), cursor)
                cursor += d * 8
        self.acc = cursor
        self.vgpr = cursor + 8 * self.m * self.n
        self.direct = [f for f in self.fragments.values() if f.side != self.staged]
        self.late = [f for f in self.direct if f.depth == 1]
        self.early = [f for f in self.direct if f.depth > 1]
        self.prefetch = sorted({f.depth for f in self.direct})
        self.cells = [
            (self.fragments["A", i], self.fragments["B", j])
            for i in range(self.m)
            for j in range(self.n)
        ]
        self.fast = [(a, c) for a, c in self.cells if min(a.depth, c.depth) > 1]
        self.slow = [(a, c) for a, c in self.cells if min(a.depth, c.depth) == 1]

    def wait(self):
        # At step t the youngest requested early operand of t was issued at
        # t-min_depth+1. Count only younger VMEM loads in its ordered stream.
        if not self.early:
            return 0
        depth = min(f.depth for f in self.early)
        return min(
            62, 2 * ((depth - 2) * len(self.direct) + sum(f.depth > depth for f in self.direct))
        )

    def verify_ring(self):
        # First use, all cyclic reuse edges incl. the backedge, and the tail.
        live = {}
        for f in self.direct:
            for t in range(f.depth - 1):
                live[f.reg(t)] = t
        for t in range(2 * self.period * 2 + 2):
            for f in self.direct:
                target = t + f.depth - 1
                if target < 4 * self.period + 2:
                    require(live.get(f.reg(target), -1) == t - 1, "fragment reuse drift")
                    live[f.reg(target)] = target
                require(live[f.reg(t)] == t, "fragment overwritten before use")


def admit(b):
    p, c = b.pipe, b.cand
    if "rings" in p or p.get("schedule",{}).get("structure",{}).get("cells"):
        raise Unsupported("Cannot substitute a fixed mapping for a synthesized pipeline")
    staged = p["staged"]
    m, n = p["wave_repeat_mn"]
    depths = p.get("fragment_depths", {})
    if (
        staged not in ("", "A", "B")
        or not all(type(x) == int and 1 <= x <= 8 for x in (m, n))
        or set(depths) != {"A", "B"}
        or any(len(depths[x]) != size for x, size in (("A", m), ("B", n)))
        or not all(
            type(d) == int and (d == 2 if staged else 1 <= d <= 4) for x in "AB" for d in depths[x]
        )
    ):
        raise Unsupported("fragment geometry/depth outside lowering domain")
    shape = [32 * m, 32 * n, 32]
    expected = dict(
        block_mnk=shape,
        wave_grid_mn=[2, 2],
        wave_mn=[16 * m, 16 * n],
        waves_per_tg=4,
        sub_k=16,
        tiles_per_round=1,
        stagger=0,
        m_fast=False,
        fragment_sets=max(depths["A"] + depths["B"]),
        instruction="v_wmma_f32_16x16x16_f16",
        lds_slots=2 if staged else 0,
        copy_slots=2 if staged else 0,
        prefetch_tiles=2 if staged else 0,
        launch_contract=dict(tile=shape, shape="full_tiles", offset_bits=32, ld_multiple=[8, 8, 1]),
    )
    expected.update(
        allocation_policy="dedicated",
        lds_layout="xor16" if staged else "none",
        lds_pad=0,
        copy_pack_bytes=16,
    )
    wrong = {k: p.get(k) for k, v in expected.items() if p.get(k) != v}
    if wrong or (c["problem"]["dtype"], c["problem"]["layout"]) != ("fp16", "rcr"):
        raise Unsupported(f"requires fp16 rcr full tiles, incompatible fields {wrong}")
    r = Mapping(b)
    if r.vgpr > 256:
        raise Unsupported(f"fragment allocation requires {r.vgpr} VGPR")
    require(
        c["threads"] == 128 and c["lds"] == r.lds and c["grid"] == p["grid"],
        "fragment launch drift",
    )
    r.verify_ring()
    return b


def render(b, ext):
    r = Mapping(admit(b))
    if ext == "hip":
        from S2_hip.fragment import render_hip

        return render_hip(r)
    require(ext == "s", "unknown fragment output")
    from S3_asm.fragment_isa import assembly

    from asm_opt.depctr import protect
    return protect(assembly(r))


def layout(b, hip, asm):
    require(hip == render(b, "hip") and asm == render(b, "s"), "fragment source or ABI drift")
    r = Mapping(b)
    # Independently enumerate lane ownership, replicated WMMA inputs and the
    # packed XOR address bijection, including the highest legal tile row.
    cells = set()
    packed = set()
    readers = Counter()
    for tid in range(128):
        lane = tid % 16
        row = (tid // 64) * 16 * r.m
        col = (tid // 32 % 2) * 16 * r.n
        for side, base in (("A", row), ("B", col)):
            for i in range(r.length[side]):
                for q in range(4):
                    pos = base + i * 16 + lane
                    readers[side, q, pos ^ (2 * q) if side == r.staged else pos] += 1
        for i in range(r.m):
            for j in range(r.n):
                for e in range(8):
                    cells.add((row + i * 16 + e * 2 + (tid // 16 % 2), col + j * 16 + lane))
        for i in range(r.panel):
            q = tid % 4
            packed.add((q, (tid // 4 + 32 * i) ^ (2 * q)))
    require(cells == {(i, j) for i in range(r.m * 32) for j in range(r.n * 32)}, "output coverage")
    require(packed == {(q, i) for q in range(4) for i in range(r.panel * 32)}, "copy coverage")
    # Every packed row or column feeds two waves, with two lane replicas each.
    for side in "AB":
        require(
            all(readers[side, q, i] == 4 for q in range(4) for i in range(32 * r.length[side])),
            "WMMA operand coverage",
        )
    return dict(
        packs_per_operand=len(packed),
        outputs=len(cells),
        abi_args=9,
        lds_bytes=r.lds,
        fragment_depths=r.depths,
        staged=r.staged,
        period=r.period,
        vgpr=r.vgpr,
    )


def emit(b, directory):
    from S3_asm.lower import emit_pair

    return emit_pair(b, directory, render(b, "s"))
