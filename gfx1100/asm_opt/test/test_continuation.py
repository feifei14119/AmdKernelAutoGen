from asm_opt.micro.continuation import matching


def test_wait_identity_follows_source_instructions_not_positions():
    proof = dict(depctr=dict(moves={"1": 3}, limits={"4": "drain"}))
    parent = dict(order=list(range(5)), proof=proof)
    order = [1, 0, 2, 4, 3]
    updated = dict(depctr=dict(moves={"0": 4}, limits={"3": "drain"}))
    assert matching(parent, order, [("stale", proof), ("ok", updated)]) == "ok"
    assert matching(parent, order, [("stale", proof)]) is None


def test_register_split_must_still_cover_same_uses():
    def split(sites, target=12):
        return dict(depctr=dict(moves={}, limits={}),
                    allocation=dict(lo=4, width=4, sites=sites, target=target))

    parent = dict(order=list(range(6)), proof=split([1, 3, 4]))
    order = [0, 2, 1, 4, 3, 5]
    assert matching(parent, order, [("different", split([2, 3, 4], 16)),
                                    ("partial", split([2, 4]))]) is None
    assert matching(parent, order, [("ok", split([2, 3, 4]))]) == "ok"


def test_fixed_guard_schedule_has_no_permutation_identity():
    from asm_opt.micro.continuation import identity, supports

    def reject():
        raise AssertionError("must not request a synthetic parent")
        yield

    order = [0, 1]
    for attrs in (dict(anchors=True, fifo=True), {}, dict(anchors=True, merge_width="x")):
        proof = dict(depctr=dict(merged_order=order, moves={}, limits={}, **attrs))
        assert not supports(proof)
        assert identity(order, proof) is None
        assert matching(dict(order=order, proof=proof), order, reject()) is None
    known = dict(depctr=dict(merged_order=order, moves={}, limits={}, merge_width="x"))
    assert supports(known)
    assert matching(dict(order=order, proof=known), order, [("unsupported",proof),("valid",known)]) == "valid"


def test_closed_batch_requires_relocatable_merge():
    from asm_opt.micro.continuation import identity, supports

    order = [0, 1]
    item = dict(lo=2, width=1, target=5, sites=[0, 1])
    d = dict(moves={}, limits={})
    batch = dict(batch=[item], before=6, after=6)
    fixed = dict(depctr=d, allocation=batch)
    assert not supports(fixed)
    assert identity(order, fixed) is None
    merged = dict(d, merged_order=order, merge_width=1)
    valid = dict(fixed, depctr=merged)
    assert supports(valid)
    assert matching(dict(order=order, proof=valid), order, [("fixed", fixed), ("merged", valid)]) == "merged"
    for unknown in (dict(kind="other"), dict(batch=[]), dict(batch=[{}]), item):
        assert not supports(dict(depctr=merged, allocation=unknown))
