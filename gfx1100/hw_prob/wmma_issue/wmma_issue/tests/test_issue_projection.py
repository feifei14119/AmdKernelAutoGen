from copy import deepcopy

from selfstudy import analyze, model, sim


def test_drain_and_reentry():
    r = deepcopy(analyze.load("single")["x_ds_load_b128_1"])
    seq = model.case_seq(r)
    out, why, _ = sim.timeline(seq, loop=True)
    assert [t - out[2] for t in out[:7]] == [-2, -1, 0, 101, 108, 143, 150]
    assert "memory" in why[3]
    for x in r["rows"]:
        if x["issue"] is not None:
            x["issue"] = 999
    assert model.predict_case(r)[0][:7] == [-2, -1, 0, 101, 108, 143, 150]


def test_salu_and_iu4_phase():
    for name in ("x_s_and_b64_1", "x_s_mov_b32_1"):
        p, t, _ = model.predict_case(analyze.load("single")[name])
        assert p[2:] == t[2:]
    raw = analyze.load("wmma_queue_v3")
    selected = [r for k, r in raw.items() if "iu4" in k]
    scores = [model.score_case(r) for r in selected]
    assert sum(s["exact"] for s in scores) > 0.90 * sum(s["n"] for s in scores)


def test_new_motifs():
    import json
    import lzma

    from selfstudy import issue_holdout as h

    with lzma.open(h.ARCHIVE) as f:
        raw = json.load(f)
    scored = h.score(raw)
    assert scored == json.loads(h.ARCHIVE.with_suffix("").read_text())
    assert scored["memory"]["exact"] == 576
    assert sum(g["rows"] for g in scored.values()) == 7128
    assert sum(g["exact"] for g in scored.values()) == 6761
