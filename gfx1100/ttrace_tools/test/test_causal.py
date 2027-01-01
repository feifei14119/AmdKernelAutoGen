import pytest

from ttrace_tools import analyze, critical_path


def raw(*waves):
    return dict(unit="ATT ticks", waves=[
        dict(wave=str(w), events=[
            dict(issue=100 * (i + 1), stall=t, pc=100 + k * 4, id=k, text="nop")
            for i, (k, t) in enumerate(items)])
        for w, items in enumerate(waves)])


def test_diamond_slack_and_invalid_edges():
    assert critical_path([1, 8, 3, 1], [[], [0], [0], [1, 2]]) == (10, [0, 0, 5, 0])
    assert critical_path([], []) == (0, [])
    with pytest.raises(ValueError):
        critical_path([1], [[0]])


def test_dynamic_loop_and_unknowns():
    data = raw([(1, 3), (2, 0), (0, 11), (1, 7)], [(1, 0)])
    edge = dict(producer=5, consumer=3, kind="RAW", distance=1)
    result = analyze(data, [None, 3, 5], edges=[edge], details=True)
    wave = result["waves"][0]
    assert wave["events"][-1]["parents"] == [[1, "RAW"]]
    assert wave["unmapped_ticks"] == 11
    assert result["causes"][0] == dict(producer=5, consumer=3, kind="RAW", ticks=7,
                                      confidence=.5, support=1, slack=4, critical_fraction=0,
                                      local_slack=0, local_critical_fraction=1)
    assert result["causes"][1]["confidence"] == 0
    with pytest.raises(ValueError):
        analyze(data, [0])


def test_alternatives_and_window():
    data = raw([(0, 0), (1, 4), (2, 6)])
    edges = [dict(producer=k, consumer=108, kind="RAW") for k in [100, 104, 104]]
    causes = analyze(data, edges=edges)["causes"]
    assert all(c["confidence"] == .5 and c["ticks"] == 3 for c in causes[:2])
    only = analyze(data, edges=edges, window=(108, 112))["causes"]
    assert len(only) == 1 and only[0]["kind"] == "outside_window"


def test_counter_evidence_is_explicit_and_ambiguous():
    data = raw([(0, 0), (1, 0), (2, 10), (3, 4)])
    for event, text in zip(data["waves"][0]["events"], [
        "ds_read_b32 v1, v0", "s_load_b32 s0, s[2:3], 0",
        "s_waitcnt lgkmcnt(0)", "s_waitcnt lgkmcnt(0)"
    ]):
        event["text"] = text
    assert all(c["producer"] is None for c in analyze(data)["causes"])
    causes = analyze(data, profile="gfx11")["causes"]
    assert [c["producer"] for c in causes] == [100, 104, None]
    assert causes[0]["ticks"] == 5 and causes[0]["confidence"] == .5
    assert causes[2]["confidence"] == 0


def test_partial_wait_crosses_branch_but_window_cannot_hide_a_drain():
    data = raw([(2, 0), (3, 0), (0, 8), (1, 4), (4, 12)])
    for event, text in zip(data["waves"][0]["events"], [
        "global_load_b32 v5, v[2:3], off", "global_load_b32 v2, v[0:1], off",
        "s_waitcnt vmcnt(1)", "s_waitcnt vmcnt(0)", "s_waitcnt vmcnt(0)"
    ]):
        event["text"] = text
    causes = analyze(data, profile="gfx11", ids=list(range(5)))["causes"]
    assert [c["producer"] for c in causes] == [2, 3, None]
    narrow = analyze(data, profile="gfx11", ids=list(range(5)), window=(2, 5))
    assert narrow["causes"][0]["producer"] is None


def test_offline_cli(tmp_path, monkeypatch, capsys):
    import json
    from ttrace_tools.__main__ import main

    code = [["s_mov_b32 s4, 1", 0, 0, 0, 0, 24], ["s_mov_b32 s3, s4", 0, 1, 0, 0, 28]]
    (tmp_path / "code.json").write_text(json.dumps(dict(code=code)))
    rec = dict(num_insts=2, num_stitched=2, wave=dict(instructions=[[0, 0, 1, 2, 0], [5, 0, 4, 5, 1]]))
    (tmp_path / "se0_wv0.json").write_text(json.dumps(rec))
    edges = tmp_path / "edges.json"
    edges.write_text('[{"producer":24,"consumer":28,"kind":"RAW"}]')
    monkeypatch.setattr("sys.argv", ["ttrace_tools", str(tmp_path), "--causal", "--details", "--edges", str(edges)])
    main()
    result = json.loads(capsys.readouterr().out)
    assert result["waves"][0]["chain_ticks"] == 5
    assert result["waves"][0]["events"][1]["parents"] == [[0, "RAW"]]
    assert result["causes"][0]["producer"] == 24


def test_external_wait_is_diagnostic_without_masking_in_window_chains():
    data = raw([(0, 2), (1, 47), (2, 0), (3, 8)])
    edges = [dict(producer=i, consumer=i+1, kind="RAW") for i in (0, 2)]
    result = analyze(data, ids=list(range(4)), edges=edges, window=(1, 4))
    assert result["waves"][0]["chain_ticks"] == 47
    assert result["waves"][0]["local_chain_ticks"] == 8
    local, outside = result["causes"]
    assert local["slack"] == 39 and local["local_slack"] == 0
    assert local["local_critical_fraction"] == 1 and local["critical_fraction"] == 0
    assert outside["producer"] is None and outside["kind"] == "outside_window"
    assert outside["confidence"] == 0 and outside["local_critical_fraction"] == 0
