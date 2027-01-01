"""Aligned Wave32 WMMA search. All strides are measured in elements."""
from dataclasses import asdict, dataclass, replace
from itertools import product
from math import ceil, isqrt
import json
from pathlib import Path

HW = json.loads((Path(__file__).parent/"hw_profile/rx7900xtx.json").read_text())["base_parameters"]
GL2_BYTES = HW["gl2_chip"]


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
    def size(self):
        return 4 if self.output == "fp32" else 2

    def __post_init__(self):
        if self.dtype not in ("fp16", "bf16") or self.output not in (self.dtype, "fp32"):
            raise ValueError("expected 16-bit operands with matching or FP32 output")
        if self.layout not in ("rcr", "rrr"):
            raise ValueError("expected RCR or RRR")
        if not all(type(i) is int and 0 < i < 2**31
                   for i in (self.m, self.n, self.k, self.lda, self.ldb, self.ldc)):
            raise ValueError("expected positive int32 dimensions and strides")
        rows, width = (self.n, self.k) if self.layout == "rcr" else (self.k, self.n)
        if self.lda < self.k or self.ldb < width or self.ldc < self.n:
            raise ValueError("overlapping rows")
        if (self.m | self.n | self.k) % 16 or (2*self.lda | 2*self.ldb | self.size*self.ldc) % 16:
            raise ValueError("expected complete WMMA fragments and B128-aligned strides")
        if max(self.m*self.lda*2, rows*self.ldb*2, self.m*self.ldc*self.size) > 2**32:
            raise ValueError("32-bit byte offset overflow")


@dataclass(frozen=True)
class Plan:
    problem: Problem
    rows: int
    cols: int
    waves_m: int
    waves_n: int
    depth: int
    relay: bool = False
    group_m: int = 1
    ahead_b: bool = False
    stagger_k: int = 0  # K elements per neighboring N tile
    wave_lds: bool = False

    @property
    def symbol(self):
        return (f"dense_{self.rows}x{self.cols}_w{self.waves_m}x{self.waves_n}"
                f"_p{self.depth}_" + ("relay" if self.relay else "direct")
                + (f"_gm{self.group_m}" if self.group_m!=1 else "") + ("_aheadB" if self.ahead_b else "")
                + (f"_sk{self.stagger_k}" if self.stagger_k else "")
                + ("_waveLDS" if self.wave_lds else ""))

    @property
    def threads(self):
        return 32*self.waves_m*self.waves_n

    @property
    def bm(self):
        return 16*self.rows*self.waves_m

    @property
    def bn(self):
        return 16*self.cols*self.waves_n

    @property
    def grid(self):
        return (self.problem.m//self.bm)*(self.problem.n//self.bn)

    @property
    def rrr(self):
        return self.problem.layout == "rrr"

    @property
    def vgprs(self):
        # v0:15 coordinates, then row and column pointers, then accumulators.
        # RRR reserves 8 packets for transpose and reuses B registers to publish.
        if self.wave_lds:
            # Per fragment: 8 WMMA operand VGPRs and one global B128 packet.
            return self.acc + 8*self.rows*self.cols + 12*(self.rows+self.cols)
        slots = self.rows*(1 if self.ahead_b else self.depth) + self.cols*self.depth
        return self.acc + self.rows*self.cols*8 + slots*8 + 32*self.rrr

    @property
    def acc(self):
        return 16+self.rows+self.cols

    @property
    def lds(self):
        if self.wave_lds:
            return self.threads//32 * 512*(self.rows+self.cols)
        return self.threads//32 * max(512*self.cols*self.depth*self.rrr, 2048*self.relay)

    def validate(self):
        if self.rows not in (1, 2, 4) or self.cols not in (1, 2, 4):
            raise ValueError("unsupported fragment repeats")
        if (self.waves_m, self.waves_n) not in GROUPS:
            raise ValueError("unsupported wave partition")
        if self.problem.m % self.bm or self.problem.n % self.bn:
            raise ValueError("partial threadgroup")
        if self.group_m < 1 or (self.problem.m//self.bm)%self.group_m or self.rrr and self.group_m!=1:
            raise ValueError("invalid M group")
        # RRR distributes a batch of K16 steps across lanes. Each K16/N16
        # pair contains four 8x8 B blocks, with one lane per block.
        if self.depth not in (1, 2, 4, 8) or self.problem.k % (16*self.depth):
            raise ValueError("invalid prefetch depth")
        if self.rrr:
            if 4*self.cols*self.depth > 32:
                raise ValueError("too many 8x8 blocks for one wave")
            # One ordered B stream of eight loads followed by all A packs.
            # Keep the whole batch representable in gfx11's 6-bit VM counter.
            if 8+2*self.rows*self.depth > 63:
                raise ValueError("RRR batch exceeds VM counter capacity")
        elif self.depth > 2 and 2*(self.rows+self.cols)*self.depth > 63:
            raise ValueError("RCR prefetch exceeds VM counter capacity")
        if type(self.stagger_k) is not int:
            raise ValueError("rotation must use integral K elements")
        if self.stagger_k and (self.rrr or self.problem.k & (self.problem.k-1)
                               or not 0 < self.stagger_k < self.problem.k
                               or self.stagger_k % (16*self.depth)):
            raise ValueError("need aligned RCR rotation within power-of-two K")
        if self.wave_lds and (self.rrr or self.depth!=1 or self.relay):
            raise ValueError("wave-local input relay needs direct RCR K16")
        if self.ahead_b and (self.rrr or self.depth!=2):
            raise ValueError("B-only prefetch needs two RCR slots")
        if self.relay and (self.problem.size != 4 or self.rrr):
            raise ValueError("C relay is for RCR FP32 output")
        if self.vgprs > 256 or self.lds > 65536:
            raise ValueError("resource capacity exceeded")

    def score(self):
        # Estimate work per vector request, penalising sparse dispatches,
        # low residency and wasted WGPs in the last round of workgroups.
        active = min(16, 1536//(8*ceil(self.vgprs/8)))
        waves = self.grid*self.threads//32
        occupancy = min(1, waves/(48*4*2), active/8)
        tail = self.grid/(ceil(self.grid/48)*48)
        reuse = self.rows*self.cols/(self.rows+self.cols)
        if self.rrr:
            # Approximate issue count per K16 in pairs of instructions.
            # A and transposed B each need two B128 reads per fragment.
            # The batch shares eight B loads and 32 byte permutations.
            transpose_pairs = (8+32)/2
            reuse = self.rows*self.cols/(self.rows+self.cols+transpose_pairs/self.depth)
        pipeline = 1.15 if not self.rrr and self.depth == 2 else 1
        return reuse*occupancy*(0.8+0.2*tail)*pipeline

    def as_dict(self):
        return dict(**asdict(self), symbol=self.symbol, score=self.score(), threads=self.threads,
                    grid=self.grid, vgprs=self.vgprs, lds=self.lds, bm=self.bm, bn=self.bn)


GROUPS = ((2, 2), (1, 2), (2, 1), (1, 1))


def _rotation_portfolio(ranked):
    """Compare channel spreading to linear K order on streaming RCR grids."""
    p = ranked[0].problem
    line = HW["line_bytes"]//2  # FP16 and BF16 operands
    simds = HW["wgp"]*HW["simds_per_wgp"]

    def covers(t):
        return t.grid*t.threads >= simds*HW["wave"]

    def rotations(tiles, offsets):
        for step in offsets:
            for t in tiles:
                if t.bn < p.n and 0 < step < p.k and step%(16*t.depth)==0:
                    yield replace(t, stagger_k=step)

    def paired(tiles):
        for t in tiles:
            yield from rotations([t], (2*line,))
            yield t

    lead = ranked[:2]
    split = []
    if all(map(covers, lead)):
        # Always compare rotated and linear traversal of the leading tiles.
        # Also test N-split partitions sharing a B panel across all M tiles.
        split = [t for t in ranked if t.waves_n > 1 and t.group_m == p.m//t.bm
                 and replace(t, waves_m=lead[0].waves_m, waves_n=lead[0].waves_n,
                             group_m=lead[0].group_m) == lead[0]]
        front = [*paired(lead), *ranked[2:5], *rotations(lead, (line,)), *paired(split)]
    else:
        # A narrow grid can be dispatch limited even with ideal channel use.
        # Keep existing defaults and probe the most reusable single-wave tile
        # that fills at least one wave per SIMD, plus partial-grid rotations.
        full = [t for t in ranked if covers(t) and t.threads == HW["wave"]
                and t.group_m == 1 and t.depth == 2]
        choice = sorted(full, key=lambda t: -(t.rows*t.cols)/(t.rows+t.cols))[:1]
        front = [*ranked[:4], *paired(choice), *rotations(choice, (line,)), *paired(lead)]
    offsets = (line, line//2, 4*line, 8*line)
    # Give N-split controls the same rotation sweep as the leading tiles,
    # before expanding unrelated shapes. Keep existing lead probes first.
    return list(dict.fromkeys([*front, *rotations(lead, offsets), *rotations(split, offsets), *ranked,
                              *rotations(ranked, (2*line, *offsets))]))


def _deep_prefetch(plans):
    # A small output grid cannot hide VM latency with independent waves
    # alone. Use free operand VGPRs for a circular window of K16 steps.
    # Compare single-wave groups first to avoid co-locating scarce waves.
    p = plans[0].problem
    first, rest = [], []
    for depth in (8, 4):
        for t in plans:
            if t.depth != 1:
                continue
            deep = replace(t, depth=depth)
            try:
                deep.validate()
            except ValueError:
                continue
            preferred = deep
            if (p.k & (p.k-1) == 0 and p.ldb & (p.ldb-1) == 0
                    and p.k > HW["line_bytes"] and p.n > t.bn):
                # Two lines in units of 16-bit elements. A rotation must
                # always cover whole prefetch windows before wrapping.
                step = HW["line_bytes"]
                if step%(16*depth)==0:
                    preferred = replace(deep, stagger_k=step)
                    rest.append(deep)
            (first if t.threads==HW["wave"] else rest).append(preferred)
    return first, rest


def _wave_relays(plans):
    # Prefer wider fragments: one cooperative B128 transfer replaces two
    # duplicated half-wave requests, at the cost of an LDS store and reads.
    p = plans[0].problem
    tiles = []
    for t in plans:
        if t.depth != 1:
            continue
        trial = replace(t, group_m=p.m//t.bm, wave_lds=True)
        if trial.vgprs <= HW["vgpr_limit"] and trial.lds <= HW["lds_per_block"]:
            tiles.append(trial)
    tiles.sort(key=lambda t: -t.rows*t.cols/(t.rows+t.cols))
    if p.k & (p.k-1) or p.ldb & (p.ldb-1):
        return tiles
    line = HW["line_bytes"]//2
    # Compare short and long K rotations on the same wave tile before
    # changing geometry. This separates traversal from LDS pipeline timing.
    width = len(GROUPS)
    return [replace(t,stagger_k=step) for i in range(0,len(tiles),width)
            for step in (line//2,2*line,line,0) if step < p.k and step%16==0
            for t in tiles[i:i+width]]


def explore(problem, count=4, *, odd_strides=0):
    if type(odd_strides) is not int or odd_strides < 0:
        raise ValueError("odd_strides must be a nonnegative integer")
    if count < 1:
        raise ValueError("positive plan count required")
    plans = []
    depths = (8, 4, 2, 1) if problem.layout == "rrr" else (2, 1)
    for r, c, (wm, wn), depth in product((1, 2, 4), (1, 2, 4), GROUPS, depths):
        plan = Plan(problem, r, c, wm, wn, depth)
        try:
            plan.validate()
        except ValueError:
            continue
        plans.append(plan)
    plans.sort(key=lambda p: -p.score())
    # Prefer distinct wave tiles before retesting TG partitions.
    unique = {}
    for plan in plans:
        unique.setdefault((plan.rows, plan.cols, plan.depth), plan)
    ranked = list(unique.values()) + [p for p in plans if p not in unique.values()]
    # Stream a B panel across neighboring M tiles before advancing N.
    # Keep the ordinary N-fast plan as a measured control.
    if problem.layout == "rcr" and problem.n > problem.m and 2*problem.n*problem.k > GL2_BYTES:
        options = []
        alternatives = []
        # Prioritize asymmetric buffering where it unlocks a wider tile.
        # One wave along N lets a TG devote all its waves to B reuse.
        # Smaller tiles and N-split TGs remain in the expanded search.
        for t in plans:
            if t.depth != 1 or problem.k%32:
                continue
            pair = replace(t, depth=2, group_m=problem.m//t.bm)
            ahead = replace(pair, ahead_b=True)
            if ahead.vgprs <= 256:
                if pair.vgprs > 256 and t.waves_n == 1:
                    options.append(ahead)
                alternatives.extend([ahead, replace(ahead, group_m=1)])
        ref = next((t for t in ranked if t.depth == 2), ranked[0])
        groups = problem.m//ref.bm
        mid = next((g for g in range(isqrt(groups),1,-1) if groups%g == 0), groups)
        options.extend([ref, replace(ref, group_m=groups), replace(ref, group_m=mid)])
        options.extend(alternatives[:4])
        for t in ranked:
            options.extend([t, replace(t, group_m=problem.m//t.bm)])
        ranked = list(dict.fromkeys(options+alternatives))
        # S6 rotates distinct matrices between launches. One B fitting in
        # MALL does not imply warm reuse, so use dispatch coverage instead.
        if problem.ldb & (problem.ldb-1) == 0 and problem.k & (problem.k-1) == 0:
            ranked = _rotation_portfolio(ranked)
    if problem.size == 4 and problem.layout == "rcr" and count > 1:
        ranked.insert(min(3, count-1), replace(ranked[0], relay=True))
    if problem.layout == "rcr" and count > 16:
        first, rest = _deep_prefetch(plans)
        local = _wave_relays(plans)
        capacity = HW["wave"]*HW["wgp"]*HW["simds_per_wgp"]
        # Preserve ordinary searches. In expanded runs compare split-wave
        # traffic reduction with deeper prefetch on sparse dispatches.
        sparse = any(t.grid*t.threads < capacity for t in plans)
        width = len(GROUPS)
        if not sparse and local and local[0].stagger_k:
            width *= 2
        probes = first + local[:width] if sparse else local[:width] + first
        ranked = ranked[:16]+probes+ranked[16:]+local[width:]+rest
    selected = ranked[:count]
    if odd_strides:
        # Odd multipliers permute the same K starts on power-of-two rings.
        two_lines = 2 * (HW["line_bytes"] // 2)
        bases = [t for t in selected if t.stagger_k == two_lines]
        seen = {t.symbol for t in selected}
        for i in range(1, odd_strides + 1):
            step = (2*i + 1) * two_lines
            if not bases or step >= problem.k:
                break
            for base in bases:
                trial = replace(base, stagger_k=step)
                trial.validate()
                if trial.symbol not in seen:
                    selected.append(trial)
                    seen.add(trial.symbol)
    return selected
