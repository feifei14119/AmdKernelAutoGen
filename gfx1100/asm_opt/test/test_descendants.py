from asm_opt.micro.feedback import descendants, refinement_seed


def test_measured_parent_and_novelty():
    past = [dict(id=k, confirmed=True, advance=True) for k in ["old", "current"]]
    pool = [
        dict(id=k, prediction=n, features=set(tags), parent=p)
        for k, n, tags, p in [
            ("r", 1, "efgh", "old"),
            ("a", 4, "ab", "current"),
            ("b", 5, "a", "current"),
            ("c", None, "cde", "current"),
        ]
    ]
    assert not descendants([], pool, 3, 11)
    assert not descendants([dict(past[-1], confirmed=False)], pool, 3, 11)
    assert not descendants([dict(past[-1], advance=False)], pool, 3, 11)
    assert not descendants(past, pool, 0, 11)
    for rows in pool, reversed(pool):
        assert [r["id"] for r in descendants(past, rows, 2, 11)] == ["a", "c"]
    assert len(pool) == 4
    assert refinement_seed(4, "a") != refinement_seed(4, "b")
    assert refinement_seed(4, "a") == refinement_seed(4, "a")


def test_diversification_only_follows_confirmed_available_parents():
    hist = [
        dict(id="absent", confirmed=True, cycles=1),
        dict(id="screen", confirmed=False, cycles=2),
        dict(id="second", confirmed=True, cycles=3),
        dict(id="first", confirmed=True, cycles=4, advance=True),
    ]
    pool = [dict(id=str(i), parent=p, features={i}, prediction=i + 1)
            for i, p in enumerate(["first"] * 4 + ["screen", "second"])]
    for rows in (pool, list(reversed(pool))):
        got = descendants(hist, iter(rows), 3, 12, diversify=True)
        assert [x["parent"] for x in got] == ["first", "first", "second"]
        assert all(r["parent"] == "first" for r in descendants(hist, rows, 2, 1, diversify=True))
    assert not descendants(hist[:-1], pool, 4, 1, diversify=True)


def test_stalled_branch_gets_one_secondary_lane_without_promotion():
    from asm_opt.micro.lineages import reserve_sibling

    def candidate(key, parent, rnd, gain, advance=False):
        return dict(id=key, parent=parent, round=rnd, gain=gain, increment=gain,
                    confirmed=True, advance=advance, cycles=100 / (1 + gain))

    first = [
        candidate("a", "source", 8, .3, True),
        candidate("b", "source", 8, .2),
        candidate("bad", "other", 8, .4),
        dict(candidate("screen", "source", 8, .7), confirmed=False),
        candidate("loss", "source", 8, -.1),
    ]
    assert reserve_sibling(first) is None
    hist = first + [candidate("c", "a", 9, .25)]
    assert reserve_sibling(hist) is first[1]
    pool = [dict(id=str(i), parent=p, prediction=i + 1, features={i})
            for i, p in enumerate(["a", "a", "a", "b", "c"])]
    selected = descendants(hist, pool, 3, 100, diversify=True)
    assert [r["parent"] for r in selected] == ["a", "a", "b"]
    assert not first[1]["advance"]
    assert reserve_sibling(hist + [candidate("trial", "b", 9, 0)]) is None
    assert reserve_sibling(hist + [candidate("trial", "a", 10, 0)]) is None
    assert reserve_sibling(hist + [candidate("next", "a", 9, .4, True)]) is None
    assert reserve_sibling([r for r in hist if r["id"] != "b"]) is None


def test_sibling_reuses_existing_generator_slot_and_requires_legal_parent(monkeypatch):
    from types import SimpleNamespace
    from asm_opt.micro import composite

    adapter = SimpleNamespace(variants=lambda space, order, source: iter([source]))
    rule = SimpleNamespace(needs_history=False, frame="order", adapter=adapter)
    monkeypatch.setitem(composite.BY_NAME, "hypothetical", rule)
    rows = [dict(id=i, family=str(i), parent="root", order=[], confirmed=True,
                 round=epoch, cycles=period, advance=advance, gain=.1, increment=.1)
            for i, (epoch, period, advance) in enumerate([
                (0, 20, True), (1, 15, True), (2, 10, True), (2, 11, False),
                (3, 12, False)])]
    rows[-1]["parent"] = 2

    def sources():
        return [p for _, _, p in composite.propose("hypothetical", None, rows, {"rejected": []})]

    assert sources() == [2, 3, 4]
    rows[3]["cycles"] = 17  # Preserve the sibling lane even outside the fastest three.
    assert sources() == [2, 3, 4]
    rows[3]["proof"] = {"hypothetical": {}}
    assert sources() == [2, 4, 1]


def test_complementary_model_errors_open_only_a_secondary_lane():
    from asm_opt.micro.lineages import reserve_sibling

    assessment = dict(converged=True, advisory_rank=True, coverage="complete")

    def candidate(key, cycles, prediction, increment):
        return dict(id=key, parent="root", round=7, confirmed=True, advance=False, gain=.4,
                    model_assessment=assessment, cycles=cycles, prediction=prediction, increment=increment)

    winner = dict(candidate("leader", 100, 92, .12), advance=True)
    near = candidate("near", 101, 97, .11)
    other = candidate("peer", 102, 109, .1)
    hist = [near, winner, other]
    assert reserve_sibling(hist) is None  # proxy/unknown scope
    assert reserve_sibling(hist, model_diversity=True) is other
    pool = [dict(id=str(i), parent=p, features={i}, prediction=i + 1)
            for i, p in enumerate(["leader", "leader", "leader", "near", "peer"])]
    picked = descendants(hist, pool, 3, 12, diversify=True, model_diversity=True)
    assert [r["parent"] for r in picked] == ["leader", "leader", "peer"]
    assert not other["advance"]

    opposite = [dict(winner, prediction=108), dict(other, prediction=95)]
    assert reserve_sibling(opposite, model_diversity=True) is opposite[1]
    for invalid in [
        dict(other, prediction=103), dict(other, prediction=95), dict(other, increment=.03),
        dict(other, confirmed=False), dict(other, parent="different"), dict(other, round=6),
        dict(other, model_assessment=dict(assessment, converged=False)),
        dict(other, model_assessment=dict(assessment, unknown=True)),
    ]:
        assert reserve_sibling([winner, invalid], model_diversity=True) is None


def test_superseded_promotions_compete_by_cycles_before_parent_cap(monkeypatch):
    from types import SimpleNamespace
    from asm_opt.micro import composite

    adapter = SimpleNamespace(variants=lambda space, order, source: iter([source]))
    rule = SimpleNamespace(needs_history=True, frame="queue", adapter=adapter)
    monkeypatch.setitem(composite.BY_NAME, "hypothetical", rule)

    for size in (3, 13):
        order = list(range(size))
        rows = [
            dict(id=i, family=str(i), order=order, confirmed=True, cycles=100 - i,
                 advance=True, proof={"control": i})
            for i in range(size)
        ]
        # Distinct controls with identical permutations, and vice versa.
        rows += [
            dict(rows[-1], id="alternate", order=order[::-1], advance=False, cycles=40),
            dict(rows[-1], id="other", proof={"control": -1}, advance=False, cycles=41),
            dict(rows[-1], id="screen", confirmed=False, advance=False, cycles=1),
        ]

        def sources():
            return [p for _, _, p in composite.propose("hypothetical", None, rows, {"rejected": []})]

        assert sources() == [size - 1, "alternate", "other", size - 2, size - 3]
        rows[size - 1]["proof"] = {"control": size - 1, "hypothetical": {}}
        assert sources()[:3] == ["alternate", "other", size - 2]
        assert size - 1 not in sources() and "screen" not in sources()
        assert all(r["advance"] for r in rows[:size])


def test_parent_priority_does_not_override_dependency_checks(monkeypatch):
    from types import SimpleNamespace
    from asm_opt.analysis import dependencies
    from asm_opt.frontend import parse
    from asm_opt.micro import composite
    from asm_opt.micro.domain import Domain

    def variants(domain, order, source):
        if not domain.accepts(order):
            raise ValueError("illegal order")
        yield source

    adapter = SimpleNamespace(variants=variants)
    rule = SimpleNamespace(needs_history=False, frame="order", adapter=adapter)
    monkeypatch.setitem(composite.BY_NAME, "hypothetical", rule)
    for second, independent in (("v_add_f32 v2, v0, v3", False), ("v_mov_b32 v2, v3", True)):
        p = parse(f"v_mov_b32 v0, v1\n{second}\ns_endpgm")
        domain = Domain(p, dependencies(p), {0, 1}, [[0, 1]])
        rows = [
            dict(id="old", family="old", order=domain.ids, cycles=10, advance=True, confirmed=True),
            dict(id="current", family="new", order=[1, 0, 2], cycles=11, advance=True, confirmed=True),
        ]
        stats = {"rejected": []}
        got = [k for _, _, k in composite.propose("hypothetical", domain, rows, stats)]
        assert got == (["current", "old"] if independent else ["old"])
        assert stats["rejected"] == ([] if independent else ["illegal order"])


def test_parent_order_ignores_superseded_promotion_flags():
    from itertools import product
    from asm_opt.micro.lineages import parent_priority

    # Even an ineligible current leader must not revive a superseded privilege.
    for flags in product((False, True), repeat=4):
        history = [dict(cycles=t, advance=advance) for t, advance in
                   zip([12, 8, 8, 6, 10, 7], [*flags, True, False], strict=True)]
        key = parent_priority(history)
        for eligible, expected in [(history, [4, 3, 5, 1, 2, 0]),
                                   (history[:4], [3, 1, 2, 0])]:
            assert all(x is history[i] for x, i in zip(sorted(eligible, key=key), expected, strict=True))


def test_paired_secondary_lane_requires_shared_samples_and_coordinates():
    from asm_opt.micro.lineages import exploration_peer

    for size in (5, 17):
        order = list(range(size))
        leader = dict(order=order)
        rival = dict(order=order, round=2, ratios=[1.] * 4, cycles=100)
        peer = dict(rival, order=order[::-1], ratios=[.97, 1.02, .98, 1.02], cycles=101)
        for rows in ([rival, peer], [peer, rival]):
            assert exploration_peer(leader, rows) is peer
        for invalid in (dict(peer, round=1), dict(peer, ratios=[]),
                        dict(peer, ratios=[.97, 1.02]), dict(peer, ratios=[.99] * 4),
                        dict(peer, order=order[1:]), dict(peer, order=order)):
            assert exploration_peer(leader, [rival, invalid]) is rival
        # The physical order, not the pre-edit permutation, distinguishes them.
        change = dict(merged_order=order[::-1], moves={}, limits={})
        edited = dict(peer, order=order, proof=dict(depctr=change))
        assert exploration_peer(leader, [rival, edited]) is edited


def test_continuation_two_lazy_lanes_ignore_producer_names(monkeypatch):
    from asm_opt.actions import continuation

    calls = []

    def extend(space, order, source, tokens, **kwargs):
        calls.append(source)
        if source.startswith("reject"):
            raise ValueError("illegal")
        for i in range(6):
            yield str(i)

    monkeypatch.setattr(continuation, "extend", extend)
    for name in ("common", "independent"):
        rows = [dict(id=i, family=f"{group}@{i}", order=[i, 1 - i], cycles=10 + i,
                     advance=i == 0, confirmed=i >= 0)
                for i, group in [(-1, "screen"), (0, "common"), (1, name), (2, "unused")]]
        calls.clear()
        stats = dict(rejected=[])
        stream = continuation.proposals(None, rows, stats, 42)
        assert next(stream)[2] == 0 and calls == ["common@0"]
        assert [row[2] for row in stream] == [1, 0] * 5 + [1]
        assert len(calls) == 2
        rows[1]["family"] = "reject@0"
        assert [row[2] for row in continuation.proposals(None, rows, stats, 42)] == [1] * 6
        assert stats == dict(rejected=["illegal"])


def test_handoff_extends_only_the_most_recent_confirmed_incumbent(monkeypatch):
    from asm_opt.actions import continuation
    from asm_opt.micro.lineages import displaced_incumbent

    monkeypatch.setattr(continuation, "extend", lambda *a, **kw: iter(["a", "b"]))
    rows = [dict(id=i, family=f"generic@{i}", order=[i], round=min(i, 2),
                 cycles=20 - i, confirmed=True, advance=i < 3) for i in range(4)]

    def stream(history):
        return [p for _, _, p in continuation.proposals(None, history, {"rejected": []}, 5)]

    assert displaced_incumbent(rows) is rows[1]
    assert stream(rows) == [2, 3, 1] * 2
    assert stream(rows[:3]) == [2, 1] * 2
    assert stream(rows + [dict(rows[3], round=3)]) == [2, 3] * 2
    for changes in (dict(round=2), dict(round=None), dict(confirmed=False)):
        history = [rows[0], dict(rows[1], **changes), *rows[2:]]
        assert displaced_incumbent(history) is None
        assert stream(history) == [2, 3] * 2


def test_handoff_uses_existing_peer_budget_after_screening():
    hist = [dict(id=p, cycles=20 - i, round=min(i, 1), confirmed=True, advance=i < 2)
            for i, p in enumerate(["previous", "leader", "peer"])]
    pool = [dict(id=f"{p}-{i}", parent=p, prediction=i+1, features={i})
            for p in ("previous", "leader", "peer") for i in range(6)]

    def selected(options, limit, covered=()):
        return [r["parent"] for r in descendants(hist, options, limit, 12,
                                                 diversify=True, covered=covered)]

    assert selected(pool, 2) == ["leader"] * 2
    assert selected(pool, 3) == ["leader"] * 2 + ["previous"]
    assert selected(pool, 3, {"previous"}) == ["leader"] * 2 + ["peer"]
    assert selected(reversed(pool), 6) == ["leader"] * 4 + ["previous", "peer"]
    assert selected(pool[6:], 3) == ["leader"] * 2 + ["peer"]
    hist.append(dict(hist[-1], round=2))
    assert selected(pool, 3) == ["leader"] * 2 + ["peer"]
