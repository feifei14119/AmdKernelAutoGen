"""Independent validation schedules, fixed before capture."""

from . import execution as ex
from . import resource_probe as rp


def configs():
    for k in range(10):
        for n in (20, 36, 52):
            yield "light", k, n, rp.cp.instrument(ex.schedule(k, True), "light", n)
    for a in (2, 4, 6, 8, 10):
        for m in (2, 4, 6, 8):
            yield from case("D" * a + "M" * m + "D" * (12 - a) + "M" * (9 - m))
    for a, b in ((2, 4), (3, 5), (5, 4), (6, 4)):
        for i, j in ((1, 3), (3, 2), (4, 3)):
            yield from case(
                "D" * a + "M" * i + "D" * b + "M" * j + "D" * (12 - a - b) + "M" * (9 - i - j)
            )
    for tag in "GWBSVA":
        for n in (2, 4, 5):
            yield from case("MMMM" + tag * n + "MMMMM")


def case(seq):
    for n in (16, 32, 48):
        yield seq, 0, n, rp.micro(seq, n)


def predictions():
    result = {}
    for tag, k, n, src in configs():
        if n in (32, 36):
            key = f"prefix{k}" if tag == "light" else tag
            result[key] = ex.core(ex.schedule(k, True)) if tag == "light" else ex.window(tag)
    return result
