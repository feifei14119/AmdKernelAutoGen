from asm_opt.analysis import dependencies
from asm_opt.frontend import parse
from asm_opt.micro.domain import Domain
from asm_opt.micro.cuts import sweep, widths
from asm_opt.micro.proof import certify


def test_synchronized_nonmatrix():
    for op in ["s_mov_b32 s{}, 5", "v_mov_b32 v{}, 7"]:
        block = ["ds_load_b32 v1, v0", "s_waitcnt lgkmcnt(0)"] + [
            op.format(i) for i in range(8, 13)
        ]
        p = parse("\n".join(block * 3))
        g = dependencies(p)
        scopes = [list(range(j, j + 7)) for j in range(0, 21, 7)]
        d = Domain(p, g, range(21), scopes)
        trace = []
        rows = list(sweep(d, [], 12, 500, trace))
        selected = [(a["width"], o) for _, o, a, _ in rows if a["fence"]]
        assert sorted(w for w, _ in selected) == list(range(1, 6))
        for w, o in selected:
            for j in (0, 7, 14):
                assert o[j + 1 : j + 1 + w] == list(range(j + 2, j + 2 + w))
            certify(p, g, o, {}, set(range(21)), 1, scopes)


def test_wait_hazard_and_truncation():
    p = parse("ds_load_b32 v1, v0\ns_waitcnt lgkmcnt(0)\nv_mov_b32 v4, v1")
    d = Domain(p, dependencies(p), range(3), [list(range(3))])
    trace = []
    assert not list(sweep(d, [], 5, 1, trace))
    assert sum(len(x["attempts"]) for x in trace) == 1
    assert [a["status"] for t in trace for a in t["attempts"]] == ["dependency"]


def test_bounded_coarse_and_fine():
    assert sorted(widths(7, 8)) == list(range(1, 8))
    assert len(widths(201, 12)) <= 14
    assert widths(201, 12, [88])[:2] == [87, 89]


def test_asymmetric_lengths_and_address_slices():
    p = parse(
        "\n".join(
            [
                "s_add_u32 s2, s4, 8",
                "s_addc_u32 s3, s5, 0",
                "global_load_b32 v4, v0, s[2:3]",
                "v_mov_b32 v9, v10",
                "v_mov_b32 v11, v12",
                "s_waitcnt vmcnt(0)",
                "v_mov_b32 v13, v14",
            ]
        )
    )
    d = Domain(p, dependencies(p), range(7), [list(range(7))])
    rows = list(sweep(d, [], 8, 200, []))
    assert any(a["mode"] == "after" and o[:4] == [3, 0, 1, 2] for _, o, a, _ in rows)
    assert all(a["copies"] == 1 for _, _, a, _ in rows)
    assert all(d.accepts(o) for _, o, _, _ in rows)


def test_reservations_survive_bad_predictions():
    from asm_opt.micro.quotas import reserve, quotas, DEFAULT_SHARES
    import pytest

    for n in range(1, 50):
        assert sum(quotas(n, DEFAULT_SHARES).values()) == n
    with pytest.raises(ValueError):
        quotas(8, {"model": 100})
    rows = [
        dict(
            id=i, parent=None, family="other", features={i}, prediction=i + 1, action={}
        )
        for i in range(50)
    ]
    for r in rows[-16:]:
        r["action"] = dict(
            cut_group=str(r["id"]),
            width=2,
            size=4,
            copies=3,
            inside=False,
            fence=True,
            mode="plain",
        )
    report = {}
    out = reserve(rows, 20, 55, 0.25, [], DEFAULT_SHARES, report)
    assert len({r["id"] for r in out}) == 20
    assert len([r for r in out if r["origin"] in ("sync", "sweep")]) == 8
    assert report["targets"]["model"] == 7
    old = dict(rows[-1], id=100, cost=1, gain=0.12, confirmed=True)
    out = reserve(rows, 20, 55, 0.05, [old], DEFAULT_SHARES, report)
    assert report["targets"]["model"] < 7
    assert any(r["origin"] == "local" and r["id"] == 49 for r in out)


def test_renaming_and_full_sweep_against_independent_permutations():
    from itertools import permutations

    patterns = []
    for base in (7, 46):
        # A non-matrix packet with one dependent load consumer in the middle.
        code = [
            "global_load_b32 v2, v0, s[0:1]",
            "s_waitcnt vmcnt(0)",
            f"v_mov_b32 v{base}, v5",
            f"v_mov_b32 v{base + 1}, v6",
            f"v_mov_b32 v{base + 2}, v2",
            f"v_mov_b32 v{base + 3}, v4",
        ]
        p = parse("\n".join(code))
        d = Domain(p, dependencies(p), range(6), [list(range(6))])
        rows = list(sweep(d, [], 12, 100, []))
        expected = {
            seq
            for seq in permutations(range(6))
            if seq[0] == 0
            and seq.index(1) < seq.index(4)
            and seq.index(1) > 1
            and [i for i in seq if i >= 2] == [2, 3, 4, 5]
        }
        assert {tuple(order) for _, order, a, _ in rows if a["fence"]} == expected
        patterns.append([(o, a) for _, o, a, _ in rows])
    assert patterns[0] == patterns[1]


def test_no_cross_region_even_when_raw_shapes_match():
    p = parse(
        "ds_load_b32 v4, v0\ns_waitcnt lgkmcnt(0)\ns_barrier\nv_add_f32 v5, v2, v3\nv_add_f32 v6, v2, v3"
    )
    g = dependencies(p)
    whole = Domain(p, g, range(5), [list(range(5))])
    split = Domain(p, g, range(5), [[0, 1, 2], [3, 4]])
    assert not list(sweep(split, [], 8, 100, []))
    assert not list(
        sweep(Domain(p, g, range(5), [list(range(5))], wait_level=0), [], 8, 100, [])
    )
    crosses = []
    for _, order, a, _ in sweep(whole, [], 8, 100, []):
        proof = certify(p, g, order, {}, whole.allowed, 1, whole.scopes)
        crosses.extend(c["kind"] for c in proof.get("crossings", []))
    assert set(crosses) == {"s_barrier", "s_waitcnt"}
