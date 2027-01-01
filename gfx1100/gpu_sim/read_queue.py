"""Experimental read queue. Parameters describe effective behavior, not die layout."""

from collections import deque
from dataclasses import dataclass, field


@dataclass
class ReadQueue:
    # One active request and eight pairs of pending admissions. No claim that
    # the hardware uses this representation. Test credit and service separately.
    credits: deque = field(default_factory=deque)
    next_pair: float = 0
    half: bool = False

    def admit(self, now):
        while len(self.credits) >= 2 and self.credits[1] <= now:
            self.credits.popleft()
            self.credits.popleft()
        return self.credits[1] if len(self.credits) >= 17 else now

    def reserve(self, start, service, waves):
        self.credits.append(start)
        if not self.half:
            self.next_pair = start + 2 * waves * service
        self.half = not self.half


class Port:
    """Shared service slots. Requests may fill holes before an older reservation."""

    def __init__(self):
        self.slots = []

    def grant(self, now, earliest, service):
        self.slots = [(a, b) for a, b in self.slots if b > now]
        start = earliest
        i = 0
        for a, b in self.slots:
            if a >= start + service:
                break
            start = max(start, b)
            i += 1
        self.slots.insert(i, (start, start + service))
        return start


# Effective remaining handoff measured in the single-read full-drain controls.
# Median period minus three matrix services, read completion and one wait.
# A candidate decomposition, not a measured FIFO latency.
RETURN_HANDOFF = 17
