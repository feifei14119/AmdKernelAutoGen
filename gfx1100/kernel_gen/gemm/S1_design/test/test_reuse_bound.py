from itertools import permutations, product
from scheduler.reuse_bound import prefix_bound


def test_prefix_bound_does_not_reject_valid_orders():
    for m, n in ((1, 2), (2, 2), (2, 3), (3, 2)):
        count = m * n
        for d1, d2 in product((1, 2), repeat=2):
            a = tuple((d1 if i % 2 else d2, 1 + i) for i in range(m))
            b = tuple((d2, 3 - j) for j in range(n))
            for release in (0.5, 1):
                bound = prefix_bound(a, b, 1, release)
                if not bound:
                    continue
                for order in permutations(range(count)):
                    margins = []
                    for side, row in enumerate((a, b)):
                        for k, (depth, latency) in enumerate(row):
                            times = [
                                t
                                for t, x in enumerate(order)
                                if divmod(x, n)[side] == k
                            ]
                            margins.append(
                                depth * count
                                + min(times)
                                - max(times)
                                - release
                                - latency
                            )
                    assert min(margins) <= bound["margin"]


def test_exact_negative_prefix_for_direct_stream():
    a = ((2, 23),) * 5
    b = ((2, 23),) * 3
    proof = prefix_bound(a, b, 1, 0.1)
    assert proof["margin"] < 0
    assert proof["prior_cells"] >= proof["prefix"]
    assert prefix_bound(a, b, 1, 0.1)["margin"] == prefix_bound(b, a, 1, 0.1)["margin"]
