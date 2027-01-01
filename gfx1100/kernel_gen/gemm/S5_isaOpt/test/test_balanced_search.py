from types import SimpleNamespace
from asm_opt.confirmation import measure


def test_reversed_confirmation_pairs_include_last_block():
    rows = list(range(7))
    clock = SimpleNamespace(sample=lambda *args: dict(p50=1))
    groups = measure(clock, rows, 52, 31, 6)
    for group in groups:
        assert len(group) == 6
        assert all(a["position"] + b["position"] == len(rows) - 1
                   for a, b in zip(group[::2], group[1::2]))
