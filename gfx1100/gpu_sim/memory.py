"""Explicit-address sensitivity model. Fully associative LRU is a hypothesis."""

from collections import Counter, OrderedDict

from .profile import check


class Hierarchy:
    def __init__(self, p, level):
        check(level in ("GL0", "GL1", "GL2", "MALL", "DRAM", "auto"), "invalid cache scenario")
        self.level = level
        self.p = p
        self.read_cycles = p.get("read_chase_cycles", p["chase_cycles"])
        self.caches = {}
        self.accesses = Counter()

    def request(self, addresses, width, simd, t, *, store=False):
        p = self.p
        if addresses is None:
            check(self.level != "auto", "need explicit global addresses for auto cache")
            self.accesses[self.level] += 1
            return self.level, 1 if width <= 4 else width // 4
        check(
            len(addresses) == 32 and all(type(a) is int and a >= 0 for a in addresses),
            "invalid global lane addresses",
        )
        lines = sorted(
            {
                pos
                for a in addresses
                for pos in range(a // p["line_bytes"], (a + width - 1) // p["line_bytes"] + 1)
            }
        )
        layers = [
            ("GL0", simd // 2, p["gl0_per_cu"]),
            ("GL1", 0, p["gl1_per_sa"]),
            ("GL2", 0, p["gl2_chip"]),
            ("MALL", 0, p["mall_bytes"]),
        ]
        costs = p["chase_cycles"] if store else self.read_cycles
        worst = None
        for line in lines:
            level = self.level
            if level == "auto":
                level = "DRAM"
                misses = []
                for name, idx, size in layers:
                    cache = self.caches.setdefault((name, idx), OrderedDict())
                    if line in cache and cache[line] <= t:
                        cache.move_to_end(line)
                        level = name
                        break
                    misses.append((cache, size))
                ready = t + costs[level]
                for cache, size in misses:
                    cache[line] = min(cache.get(line, ready), ready)
                    cache.move_to_end(line)
                    if len(cache) > size // p["line_bytes"]:
                        cache.popitem(last=False)
            self.accesses[level] += 1
            if worst is None or costs[level] > costs[worst]:
                worst = level
        return worst, len(lines)
