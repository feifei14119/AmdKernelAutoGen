"""Composable neighborhood operators on a dependency-constrained permutation."""

from dataclasses import dataclass
from ..core import require

PRESETS = {
    "standard": (10000, 256, 16, 0),
    "deep": (100000, 2000, 64, 0),
    "exhaustive-window": (10000, 512, 16, 1000000),
    "research": (1000000, 4096, 64, 2000000),
    "smoke": (256, 32, 6, 0),
}


@dataclass(frozen=True)
class Limits:
    fast: int
    steady: int
    width: int
    window: int
    restarts: int = 8
    local: int = 256
    free_matrix: bool = True
    free_reads: bool = True
    cpu_seconds: int = 0
    detail: int = 48
    polish: int = 0
    structural_hints: bool = True
    relaxation: str = "adaptive"

    def __post_init__(self):
        require(
            all(
                type(v) is int and v > 0
                for v in (self.fast, self.steady, self.width, self.restarts, self.local)
            )
            and self.steady <= self.fast
            and type(self.window) is int
            and self.window >= 0
            and type(self.cpu_seconds) is int
            and self.cpu_seconds >= 0
            and type(self.structural_hints) is bool
            and (self.structural_hints or not self.polish)
            and self.relaxation in ("strict", "adaptive", "free")
            and type(self.detail) is int
            and self.detail >= 0
            and type(self.polish) is int
            and self.polish >= 0
            and (not self.polish or (self.detail >= 2 and not self.cpu_seconds))
            and type(self.free_matrix) is bool
            and type(self.free_reads) is bool,
            "bad search limits",
        )

    @classmethod
    def preset(cls, name, **settings):
        require(name in PRESETS, "unknown search mode")
        cfg = dict(zip(("fast", "steady", "width", "window"), PRESETS[name]))
        require(settings.keys() <= cls.__dataclass_fields__.keys(), "unknown search limit")
        return cls(**(cfg | settings))


def legal(need, seq):
    seen = 0
    for i in seq:
        if need[i] & ~seen or seen >> i & 1:
            return False
        seen |= 1 << i
    return seen == (1 << len(need)) - 1


def mutate(seq, rng):
    i, j = sorted(rng.sample(range(len(seq)), 2))
    j += 1
    block = seq[i:j]
    kind = rng.choice(("swap", "insert", "rotate", "reverse", "interleave"))
    if kind == "swap":
        block = block[-1:] + block[1:-1] + block[:1]
    elif kind == "reverse":
        block = block[::-1]
    elif kind == "interleave":
        mid = (len(block) + 1) // 2
        block = tuple(v for pair in zip(block[:mid], block[mid:]) for v in pair) + (
            block[mid - 1 : mid] if len(block) % 2 else ()
        )
    else:
        pivot = (
            rng.choice((1, len(block) - 1)) if kind == "insert" else rng.randrange(1, len(block))
        )
        block = block[pivot:] + block[:pivot]
    return kind, seq[:i] + block + seq[j:]


def combine(actions, extra):
    """Compose disjoint DSL regions only. Overlap needs a new proof, never overwrite."""
    used = {j for a in actions for j in a["region"]}
    return actions + [a for a in extra if used.isdisjoint(a["region"])]
