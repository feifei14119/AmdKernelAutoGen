"""Soft periodic issue targets. Never substitute these for ScheduleContract."""

from dataclasses import dataclass
from math import isfinite

from .core import digest, require


def _number(x):
    return type(x) in (int, float) and isfinite(x)


@dataclass(frozen=True)
class IssueWindow:
    """Event start bounds in SCLK from the unrolled loop head."""

    earliest: float
    preferred: float
    latest: float
    event: int
    span: float

    def __post_init__(self):
        require(all(map(_number, (self.earliest, self.preferred, self.latest, self.span)))
                and 0 <= self.earliest <= self.preferred <= self.latest
                and self.span >= 0 and type(self.event) is int and self.event >= 0,
                "invalid issue window")


@dataclass(frozen=True)
class TimingEdge:
    """Anonymous event dependency, distance measured in unrolled loop traversals."""

    source: int
    target: int
    lag: float
    distance: int

    def __post_init__(self):
        require(all(type(i) is int and i >= 0 for i in (self.source, self.target))
                and type(self.distance) is int and _number(self.lag), "invalid timing edge")


@dataclass(frozen=True)
class TimingContract:
    """SCLK per step. Resource services are also normalized per step.

    Windows use original instruction IDs. Instructions sharing an event have
    one collective span. Virtual events may have no physical instructions.
    """

    target_ii: float
    period: int
    windows: dict[int, IssueWindow]
    resources: dict[str, float]
    edges: tuple[TimingEdge, ...]
    confidence: str
    event_count: int

    def __post_init__(self):
        require(_number(self.target_ii) and self.target_ii > 0
                and type(self.period) is int and self.period > 0
                and type(self.event_count) is int and self.event_count >= 0
                and self.confidence in ("bound", "calendar"), "invalid timing target")
        require(all(isinstance(k, str) and _number(v) and v >= 0
                    for k, v in self.resources.items()), "invalid resource service")
        require(all(isinstance(e, TimingEdge) and max(e.source, e.target) < self.event_count
                    for e in self.edges), "unknown timing endpoint")
        events = {}
        for i, w in self.windows.items():
            require(type(i) is int and i >= 0 and isinstance(w, IssueWindow)
                    and w.event < self.event_count and events.setdefault(w.event, w) == w,
                    "invalid physical timing mapping")

    @property
    def digest(self):
        return digest(self)
